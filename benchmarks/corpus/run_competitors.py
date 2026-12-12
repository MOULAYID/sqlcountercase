"""Run the pinned ParSEval and sqleq refuters on the trusted version 1 corpus."""

import argparse
import json
import platform
import re
import sqlite3
import subprocess
from collections import Counter
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

from benchmarks.comparison.run import (
    SQLEQ_ENGINE,
    SQLEQ_IMAGE,
    SQLEQ_REVISION,
    SQLEQ_ROWS,
    SQLEQ_SEED,
    SQLEQ_TIMEOUT,
    SQLEQ_TRIALS,
    parseval_environment,
    run_sqleq_sql,
)
from benchmarks.corpus.run_oracles import (
    CORPUS_PATH,
    SIDES,
    _load_fixture,
    _observe,
    corpus_digest,
    observation_key,
    table_definitions,
)

_SQLEQ_TABLE = re.compile(
    r'(?:public\.)?(?P<quote>"?)(?P<name>[A-Za-z_][A-Za-z_0-9]*)(?P=quote)'
    r'=\[(?P<rows>[^\[\]]*)\]'
)
_SQLEQ_INTEGER = re.compile(r"'(-?(?:0|[1-9][0-9]{0,18}))'")


def decode_sqleq_witness(stdout):
    """Decode sqleq's table groups as data, with no executable SQL."""
    prefix = "counterexample:"
    lines = [line for line in stdout.splitlines() if line.startswith(prefix)]
    if len(lines) != 1:
        raise ValueError("expected one sqleq counterexample line")
    text = lines[0][len(prefix):].strip()
    tables = {}
    offset = 0
    for match in _SQLEQ_TABLE.finditer(text):
        if text[offset:match.start()].strip() or match["name"] in tables:
            raise ValueError("unexpected sqleq witness text or duplicate table")
        offset = match.end()
        rows = []
        if match["rows"]:
            for row in match["rows"].split("; "):
                if not row.startswith("(") or not row.endswith(")"):
                    raise ValueError("unexpected sqleq witness row")
                cells = []
                for cell in row[1:-1].split(","):
                    if cell == "NULL":
                        cells.append(None)
                        continue
                    integer = _SQLEQ_INTEGER.fullmatch(cell)
                    if integer is None:
                        raise ValueError("unexpected sqleq witness cell")
                    cells.append(int(integer[1]))
                rows.append(cells)
        tables[match["name"]] = rows
    if not tables or text[offset:].strip():
        raise ValueError("sqleq witness did not contain a complete table listing")
    return tables


def _wire_rows(rows):
    if not isinstance(rows, (list, tuple)):
        raise ValueError("witness rows must be a sequence")
    encoded = []
    for row in rows:
        if not isinstance(row, (list, tuple)):
            raise ValueError("witness row must be a sequence")
        cells = []
        for value in row:
            if value is not None and (type(value) is not int or not -(2**63) <= value < 2**63):
                raise ValueError("witness cell is outside the signed integer/NULL domain")
            cells.append(None if value is None else str(value))
        encoded.append(cells)
    return encoded


def replay_tables(schema, case, tables):
    """Replay the supplied fixture directly on SQLite, including key checks."""
    widths = {table["name"]: len(table["columns"]) for table in schema["tables"]}
    if not isinstance(tables, Mapping) or tables.keys() - widths.keys():
        raise ValueError("witness contains an undeclared table")
    fixture = {name: _wire_rows(tables.get(name, [])) for name in widths}
    for name, rows in fixture.items():
        if any(len(row) != widths[name] for row in rows):
            raise ValueError(f"witness row width differs from schema for {name}")
    with closing(sqlite3.connect(":memory:")) as connection:
        _load_fixture(connection, "sqlite", schema, fixture)
        observations = {side: _observe(connection, case["queries"][side]["sql"]) for side in SIDES}
    diverges = observation_key(observations["left"]) != observation_key(observations["right"])
    return {"fixture": fixture, "observations": observations, "diverges": diverges}


def run_parseval_case(disprove, schema, case):
    ddl = ";\n".join(sql for _, sql in table_definitions("sqlite", schema))
    left, right = (case["queries"][side]["sql"] for side in SIDES)
    try:
        result = disprove(left, right, ddl, "sqlite", "sqlite:///:memory:")
    except Exception as error:
        return {"verdict": "PROCESS_ERROR", "error": f"{type(error).__name__}: {error}"}
    record = {"verdict": str(result.verdict), "error": result.error}
    if result.proof is None:
        return record
    try:
        replay = replay_tables(schema, case, result.proof.tables)
        reported = result.proof.results
        if reported is not None:
            tool_bags = [Counter(map(tuple, _wire_rows(rows))) for rows in reported]
            replay_bags = [observation_key(replay["observations"][side])[1] for side in SIDES]
            replay["reported_bags_match"] = tool_bags == replay_bags
        else:
            replay["reported_bags_match"] = None
        record["sqlite_replay"] = replay
    except (sqlite3.Error, ValueError) as error:
        record["sqlite_replay"] = {"error": str(error)}
    return record


def run_sqleq_case(schema, case):
    statements = [sql for _, sql in table_definitions("postgres", schema)]
    statements.extend(case["queries"][side]["sql"] for side in SIDES)
    try:
        record = run_sqleq_sql(";\n".join((*statements, "")))
    except (OSError, subprocess.SubprocessError) as error:
        return {"verdict": "PROCESS_ERROR", "error": str(error)}
    if record["verdict"] == "NOT-EQUIVALENT":
        try:
            record["sqlite_replay"] = replay_tables(schema, case, decode_sqleq_witness(record["stdout"]))
        except (sqlite3.Error, ValueError) as error:
            record["sqlite_replay"] = {"error": str(error)}
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=("parseval", "sqleq"))
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument("--case", help="Run a single corpus case by ID")
    parser.add_argument("--output", type=Path, help="Save the JSON report to this file")
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    cases = [case for case in corpus["cases"] if args.case is None or case["id"] == args.case]
    if not cases:
        parser.error(f"unknown case: {args.case}")
    environment = {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version}
    if args.tool == "parseval":
        try:
            environment.update(parseval_environment())
        except ValueError as error:
            parser.error(str(error))
        from parseval import disprove

        environment.update(search={"engine": "sqlite", "configuration": "tool defaults"})
        records = {
            case["id"]: run_parseval_case(disprove, corpus["schemas"][case["schema"]], case)
            for case in cases
        }
    else:
        try:
            image_id = subprocess.check_output(
                ["docker", "image", "inspect", SQLEQ_IMAGE, "--format", "{{.Id}}"], text=True
            ).strip()
        except (OSError, subprocess.SubprocessError) as error:
            parser.error(f"pinned sqleq image unavailable: {error}")
        environment.update(
            image=SQLEQ_IMAGE, image_id=image_id, source_revision=SQLEQ_REVISION,
            search={"engine": SQLEQ_ENGINE, "seed": SQLEQ_SEED, "trials": SQLEQ_TRIALS,
                    "rows": SQLEQ_ROWS, "client_timeout_seconds": SQLEQ_TIMEOUT},
        )
        records = {
            case["id"]: run_sqleq_case(corpus["schemas"][case["schema"]], case) for case in cases
        }
    report = {
        "format": "queryproof.benchmark-competitor",
        "version": "1",
        "corpus_version": corpus["version"],
        "corpus_sha256": corpus_digest(corpus),
        "tool": args.tool,
        "environment": environment,
        "cases": records,
    }
    output = json.dumps(report, indent=2) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
