"""Run checked-in synthetic cases through the reference and competitor tools."""

import argparse
import json
import platform
import re
import sqlite3
import subprocess
import tempfile
from collections import Counter
from contextlib import closing
from importlib.metadata import distribution
from pathlib import Path

from queryproof import observation_fixtures, same_bag

CORPUS = Path(__file__).with_name("cases.json")
PARSEVAL_REVISION = "c2e0b2dac90b7ad86e3184a0753cfc64657e75b7"
PARSEVAL_ARCHIVE_SHA256 = "0b55aef40f8aa5c2773736485757c4dd88e418bef671d7bd4e1ef3ce3f47f9fa"
SQLEQ_REVISION = "a457a973a568cd66be79f3583ac32b526c32e774"
SQLEQ_IMAGE = "queryproof-sqleq:a457a973a568"
SQLEQ_TIMEOUT = 90
SQLEQ_ENGINE = "postgres"
SQLEQ_SEED = 0
SQLEQ_TRIALS = 120
SQLEQ_ROWS = 5


def sqlite_results(schema, case, rows):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute(schema)
        connection.executemany("INSERT INTO observations VALUES (?, ?)", rows)
        cursors = [connection.execute(case[side]) for side in ("left", "right")]
        if any(len(cursor.description) != 1 for cursor in cursors):
            raise ValueError(f"{case['id']}: expected a single result column")
        return [cursor.fetchall() for cursor in cursors]


def reference(schema, case):
    labeled_rows = list(enumerate(case["fixture"], start=1))
    left, right = sqlite_results(schema, case, labeled_rows)
    if (Counter(left) != Counter(right)) != (case["expected"] == "inequivalent"):
        raise ValueError(f"{case['id']}: labeled fixture disagrees with expected result")

    for tried, values in enumerate(observation_fixtures(4), start=1):
        rows = list(enumerate(values, start=1))
        left, right = sqlite_results(schema, case, rows)
        if not same_bag(left, right, left_arity=1, right_arity=1):
            return {
                "verdict": "COUNTEREXAMPLE_FOUND",
                "tried": tried,
                "rows": rows,
                "results": [left, right],
            }
    return {"verdict": "NO_COUNTEREXAMPLE_FOUND", "tried": tried}


def run_parseval(schema, case):
    from parseval import disprove

    result = disprove(case["left"], case["right"], schema, "sqlite", "sqlite:///:memory:")
    record = {"verdict": result.verdict, "error": result.error}
    if result.proof is not None:
        tables = result.proof.tables
        left, right = sqlite_results(schema, case, tables["observations"])
        reported = result.proof.results
        record.update({
            "tables": tables,
            "reported_results": reported,
            "independent_results": [left, right],
            "replayed": reported is not None and Counter(left) != Counter(right)
            and [Counter(left), Counter(right)] == list(map(Counter, reported)),
        })
    return record


def run_sqleq(schema, case):
    record = run_sqleq_sql(";\n".join((schema, case["left"], case["right"], "")))
    if record["verdict"] == "NOT-EQUIVALENT":
        record["sqlite_replay"] = replay_sqleq(schema, case, record["stdout"].splitlines())
    return record


def run_sqleq_sql(sql):
    with tempfile.TemporaryDirectory(prefix="queryproof-cases-") as directory:
        path = Path(directory, "pair.sql")
        path.write_text(sql, encoding="utf-8")
        name = path.parent.name
        command = [
            "docker", "run", "--rm", "--name", name, "--network", "none",
            "--mount", f"type=bind,source={path.parent},target=/cases,readonly",
            SQLEQ_IMAGE, "file", "/cases/pair.sql",
            "--engine", SQLEQ_ENGINE, "--seed", str(SQLEQ_SEED),
            "--trials", str(SQLEQ_TRIALS), "--rows", str(SQLEQ_ROWS),
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, encoding="utf-8", timeout=SQLEQ_TIMEOUT
            )
        except subprocess.TimeoutExpired:
            cleanup = subprocess.run(
                ["docker", "rm", "--force", name], capture_output=True, text=True, timeout=15
            )
            return {
                "verdict": "TIMEOUT",
                "timeout_seconds": SQLEQ_TIMEOUT,
                "cleanup_exit_code": cleanup.returncode,
                "cleanup_stderr": cleanup.stderr,
            }
    lines = result.stdout.splitlines()
    return {
        "verdict": lines[0] if result.returncode == 0 and lines else "PROCESS_ERROR",
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def replay_sqleq(schema, case, lines):
    """Decode only this corpus's integer/NULL table from sqleq's text report."""
    witness = next((line for line in lines if line.startswith("counterexample:")), "")
    match = re.search(r'(?:^|[ .])"?observations"?=\[([^\[\]]*)\]', witness)
    if not match:
        return {"replayed": False, "reason": "observations table missing from witness text"}
    rows = []
    if match[1]:
        for item in match[1].split("; "):
            pair = re.fullmatch(r"\('(-?[0-9]+)',(NULL|'-?[0-9]+')\)", item)
            if not pair:
                return {"replayed": False, "reason": "unexpected witness row format"}
            rows.append((int(pair[1]), None if pair[2] == "NULL" else int(pair[2][1:-1])))
    try:
        left, right = sqlite_results(schema, case, rows)
    except sqlite3.DatabaseError as error:
        return {"replayed": False, "rows": rows, "reason": str(error)}
    return {"replayed": Counter(left) != Counter(right), "rows": rows, "results": [left, right]}


def parseval_environment():
    installed = distribution("parseval")
    origin = json.loads(installed.read_text("direct_url.json") or "{}")
    hashes = origin.get("archive_info", {}).get("hashes", {})
    if installed.version != "1.1.0" or hashes.get("sha256") != PARSEVAL_ARCHIVE_SHA256:
        raise ValueError("this runner expects ParSEval 1.1.0 from the pinned source archive")
    return {"parseval": installed.version, "source_revision": PARSEVAL_REVISION}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=("reference", "parseval", "sqleq"))
    parser.add_argument("--case", help="Run a single corpus case by ID")
    parser.add_argument("--output", type=Path, help="Save JSON results here")
    args = parser.parse_args()
    runners = {"reference": reference, "parseval": run_parseval, "sqleq": run_sqleq}
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    cases = [case for case in corpus["cases"] if args.case is None or case["id"] == args.case]
    if not cases:
        parser.error(f"unknown case: {args.case}")
    environment = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version}
    if args.tool == "parseval":
        try:
            environment.update(parseval_environment())
        except ValueError as error:
            parser.error(str(error))
    if args.tool == "sqleq":
        environment["image"] = SQLEQ_IMAGE
        environment["source_revision"] = SQLEQ_REVISION

    report = {"tool": args.tool, "environment": environment, "cases": {}}
    for case in cases:
        report["cases"][case["id"]] = runners[args.tool](corpus["schema"], case)

    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
