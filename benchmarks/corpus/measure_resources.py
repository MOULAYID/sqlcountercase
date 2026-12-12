"""Measure corpus coverage and refutation resources inside Linux cgroups."""

import argparse
import json
import platform
import sqlite3
import subprocess
import sys
from contextlib import redirect_stdout
from itertools import chain
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from uuid import uuid4

from benchmarks.comparison.run import (
    SQLEQ_ENGINE,
    SQLEQ_REVISION,
    SQLEQ_ROWS,
    SQLEQ_SEED,
    SQLEQ_TIMEOUT,
    SQLEQ_TRIALS,
    parseval_environment,
)
from benchmarks.corpus.run_competitors import decode_sqleq_witness, replay_tables
from benchmarks.corpus.run_oracles import CORPUS_PATH, SIDES, corpus_digest, table_definitions

TOOLS = ("queryproof", "parseval", "sqleq")
CGROUP = Path("/sys/fs/cgroup")
IMAGE = "queryproof-corpus-measurement:v1"
MAX_FIXTURES = 120
SQLITE_TIMEOUT = 2
ROW_BOUND = 2
DOMAIN = (-1, 0, 1)


def cpu_usage(cgroup):
    fields = dict(line.split() for line in (cgroup / "cpu.stat").read_text().splitlines())
    return int(fields["usage_usec"])


def measure(call, cgroup=CGROUP):
    """Measure one call, sampling the cgroup before any independent replay."""
    initial_cpu = cpu_usage(cgroup)
    started = perf_counter_ns()
    result = call()
    wall = perf_counter_ns() - started
    metrics = {
        "wall_ns": wall,
        "cpu_usec": cpu_usage(cgroup) - initial_cpu,
        "peak_memory_bytes": int((cgroup / "memory.peak").read_text()),
    }
    return result, metrics


def _queryproof(schema, left, right):
    from queryproof import (
        Column, ColumnType, ForeignKey, Schema, SearchBudget, SQLiteLimits, Table,
        generate_edge_fixtures, generate_fixtures, search_fixtures,
    )

    declaration = Schema(tuple(
        Table(
            table["name"],
            tuple(Column(c["name"], c["nullable"], ColumnType(c["type"])) for c in table["columns"]),
            primary_key=table["primary_key"],
            foreign_keys=tuple(ForeignKey(**key) for key in table["foreign_keys"]),
        )
        for table in schema["tables"]
    ))
    targeted = list(generate_edge_fixtures(declaration))
    signatures = {tuple(fixture.values()) for fixture in targeted}
    remaining = (
        fixture for fixture in generate_fixtures(
            declaration, max_rows_per_table=ROW_BOUND, integer_domain=DOMAIN
        )
        if tuple(fixture.values()) not in signatures
    )
    decision = search_fixtures(
        declaration, chain(targeted, remaining), left, right,
        budget=SearchBudget(max_fixtures=MAX_FIXTURES, timeout_seconds=SQLEQ_TIMEOUT),
        limits=SQLiteLimits(timeout_seconds=SQLITE_TIMEOUT),
    )
    record = {"native_verdict": str(decision.verdict), "fixtures_checked": decision.fixtures_checked}
    if decision.diagnostic is not None:
        record["diagnostic"] = decision.diagnostic.message
        record["limit"] = decision.diagnostic.limit
    tables = decision.evidence.fixture if decision.evidence is not None else None
    return record, tables, None


def _parseval(schema, left, right):
    from parseval import disprove

    ddl = ";\n".join(sql for _, sql in table_definitions("sqlite", schema))
    decision = disprove(left, right, ddl, "sqlite", "sqlite:///:memory:")
    tables = decision.proof.tables if decision.proof is not None else None
    return {"native_verdict": str(decision.verdict), "diagnostic": decision.error}, tables, None


def _sqleq(schema, left, right):
    statements = [sql for _, sql in table_definitions("postgres", schema)]
    with TemporaryDirectory(prefix="queryproof-measure-") as directory:
        path = Path(directory, "pair.sql")
        path.write_text(";\n".join((*statements, left, right, "")), encoding="utf-8")
        try:
            result = subprocess.run(
                ["/opt/sqleq/sqleq-fuzz", "file", str(path), "--engine", SQLEQ_ENGINE,
                 "--seed", str(SQLEQ_SEED), "--trials", str(SQLEQ_TRIALS), "--rows", str(SQLEQ_ROWS)],
                capture_output=True, text=True, timeout=SQLEQ_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return {"native_verdict": "TIMEOUT", "limit": "tool_wall_seconds"}, None, None
    lines = result.stdout.splitlines()
    first = lines[0] if result.returncode == 0 and lines else "PROCESS_ERROR"
    record = {"native_verdict": first, "exit_code": result.returncode}
    caveats = [line for line in lines[1:] if line.startswith(("partial:", "caveat:"))]
    if caveats or result.stderr.strip():
        record["diagnostic"] = "\n".join([*caveats, result.stderr.strip()]).strip()
    return record, None, result.stdout


def assess(record, tables, stdout, schema, case):
    """Classify native decisions using independent replay for witness claims."""
    verdict = record["native_verdict"]
    if verdict in {"COUNTEREXAMPLE_FOUND", "NEQ", "NOT-EQUIVALENT"}:
        try:
            if verdict == "NOT-EQUIVALENT":
                tables = decode_sqleq_witness(stdout)
            if tables is None:
                raise ValueError("tool did not return a fixture")
            replay = replay_tables(schema, case, tables)
        except (ValueError, sqlite3.Error) as error:
            return {"outcome": "unconfirmed_witness", "replay_error": str(error)}
        return {
            "outcome": "witness" if replay["diverges"] else "unconfirmed_witness",
            "witness_rows": sum(map(len, replay["fixture"].values())),
            "witness_fixture": replay["fixture"],
        }
    if verdict in {"NO_COUNTEREXAMPLE_FOUND", "NO-COUNTEREXAMPLE"}:
        return {"outcome": "inconclusive" if record.get("diagnostic") else "no_witness"}
    if verdict == "UNKNOWN" and record.get("diagnostic") == "no counterexample found":
        return {"outcome": "no_witness"}
    if verdict in {"INCONCLUSIVE", "TIMEOUT", "UNKNOWN", "UNSUPPORTED"} or verdict.startswith("NOT-COMPARABLE"):
        return {"outcome": "inconclusive"}
    return {"outcome": "error"}


def _worker(tool, corpus, case_id):
    case = next(case for case in corpus["cases"] if case["id"] == case_id)
    schema = corpus["schemas"][case["schema"]]
    left, right = (case["queries"][side]["sql"] for side in SIDES)
    invoke = {"queryproof": _queryproof, "parseval": _parseval, "sqleq": _sqleq}[tool]
    with redirect_stdout(sys.stderr):
        (record, tables, stdout), resources = measure(lambda: invoke(schema, left, right))
    outcome = assess(record, tables, stdout, schema, case)
    return {**record, **outcome, "resources": resources}


def _probe():
    cpu_info = Path("/proc/cpuinfo").read_text()
    model = next((line.split(":", 1)[1].strip() for line in cpu_info.splitlines()
                  if line.startswith("model name")), None)
    return {
        "os": platform.platform(),
        "cpu_model": model,
        "cpu_max": (CGROUP / "cpu.max").read_text().strip(),
        "memory_max_bytes": int((CGROUP / "memory.max").read_text()),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "parseval": parseval_environment(),
        "postgres": subprocess.check_output(
            ["/opt/sqleq/postgresql/postgresql-17.11.0-x86_64-unknown-linux-gnu/bin/postgres", "--version"],
            text=True,
        ).strip(),
        "sqleq_revision": SQLEQ_REVISION,
        "memory_peak_available": int((CGROUP / "memory.peak").read_text()) > 0,
    }


def _container(arguments, image):
    root = CORPUS_PATH.parents[2]
    name = f"queryproof-measure-{uuid4().hex}"
    command = [
        "docker", "run", "--rm", "--name", name, "--network", "none", "--cgroupns", "private",
        "--cpus", "1", "--memory", "512m", "--memory-swap", "512m", "--pids-limit", "128",
        "--mount", f"type=bind,source={root / 'src'},target=/work/src,readonly",
        "--mount", f"type=bind,source={root / 'benchmarks'},target=/work/benchmarks,readonly",
        "--workdir", "/work", "--env", "PYTHONPATH=/work/src", "--env", "PYTHONDONTWRITEBYTECODE=1",
        image, "python", "-m", "benchmarks.corpus.measure_resources", *arguments,
    ]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=SQLEQ_TIMEOUT + 15)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True, timeout=15)
        return {"native_verdict": "CONTAINER_TIMEOUT", "outcome": "inconclusive", "limit": "outer_timeout"}
    if result.returncode:
        return {"native_verdict": "CONTAINER_ERROR", "outcome": "error",
                "exit_code": result.returncode, "diagnostic": result.stderr.strip()}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"native_verdict": "INVALID_WORKER_OUTPUT", "outcome": "error",
                "diagnostic": (result.stderr or result.stdout).strip()}


def summarize(samples, cases):
    """Aggregate trial resources and coverage by case and inequivalent tag."""
    summary = {}
    tags = sorted({tag for case in cases if case["label"] == "inequivalent" for tag in case["tags"]})
    for tool in TOOLS:
        trials = [sample for sample in samples if sample["tool"] == tool]
        outcomes = {
            case["id"]: {sample["outcome"] for sample in trials if sample["case"] == case["id"]}
            for case in cases
        }
        inequivalent = {case["id"] for case in cases if case["label"] == "inequivalent"}
        equivalent = outcomes.keys() - inequivalent
        detections = {case_id for case_id in inequivalent if "witness" in outcomes[case_id]}
        resources = {}
        for outcome in sorted({trial["outcome"] for trial in trials}):
            valid = [trial["resources"] for trial in trials
                     if trial["outcome"] == outcome and "resources" in trial]
            if valid:
                resources[outcome] = {
                    "samples": len(valid),
                    "median_wall_ns": median(item["wall_ns"] for item in valid),
                    "median_cpu_usec": median(item["cpu_usec"] for item in valid),
                    "median_peak_memory_bytes": median(item["peak_memory_bytes"] for item in valid),
                    "max_peak_memory_bytes": max(item["peak_memory_bytes"] for item in valid),
                }
        summary[tool] = {
            "detected_cases": len(detections),
            "detected_in_every_repeat": sum(outcomes[case_id] == {"witness"} for case_id in inequivalent),
            "inequivalent_cases": len(inequivalent),
            "controls_with_witness": sum("witness" in outcomes[case_id] for case_id in equivalent),
            "equivalent_controls": len(equivalent),
            "cases_with_inconclusive_outcome": sum("inconclusive" in statuses for statuses in outcomes.values()),
            "cases_with_error_or_unconfirmed_witness": sum(
                bool(statuses & {"error", "unconfirmed_witness"}) for statuses in outcomes.values()
            ),
            "unstable_case_outcomes": sum(len(statuses) > 1 for statuses in outcomes.values()),
            "by_tag": {
                tag: {
                    "detected": sum(case["id"] in detections for case in cases if tag in case["tags"]),
                    "inequivalent": sum(
                        case["id"] in inequivalent for case in cases if tag in case["tags"]
                    ),
                }
                for tag in tags
            },
            "resources_by_outcome": resources,
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH,
                        help="Corpus manifest under the mounted benchmarks directory")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--case", help="Limit the host run to one corpus case")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", choices=(*TOOLS, "probe"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    if args.worker:
        print(json.dumps(_probe() if args.worker == "probe" else _worker(args.worker, corpus, args.case)))
        return
    try:
        manifest = args.corpus.resolve().relative_to(CORPUS_PATH.parents[1].resolve())
    except ValueError:
        parser.error("--corpus must be under the repository's benchmarks directory")
    worker_corpus = "/work/benchmarks/" + manifest.as_posix()
    cases = [case for case in corpus["cases"] if args.case is None or case["id"] == args.case]
    if not cases or args.repeats < 1:
        parser.error("specify an existing case and at least one repetition")
    environment = _container(["--worker", "probe"], args.image)
    if not environment.get("memory_peak_available"):
        parser.error(f"cgroup measurement preflight failed: {environment}")
    environment["image_id"] = subprocess.check_output(
        ["docker", "image", "inspect", args.image, "--format", "{{.Id}}"], text=True
    ).strip()
    samples = []
    for repeat in range(args.repeats):
        offset = repeat % len(TOOLS)
        for case in cases:
            for tool in (*TOOLS[offset:], *TOOLS[:offset]):
                record = _container(
                    ["--worker", tool, "--case", case["id"], "--corpus", worker_corpus], args.image
                )
                samples.append({"tool": tool, "case": case["id"], "repeat": repeat + 1, **record})
    report = {
        "format": "queryproof.benchmark-resources",
        "version": "1",
        "corpus_sha256": corpus_digest(corpus),
        "environment": environment,
        "search": {
            "queryproof": {"max_fixtures": MAX_FIXTURES, "max_rows_per_table": ROW_BOUND,
                           "integer_domain": DOMAIN, "fixture_timeout_seconds": SQLITE_TIMEOUT},
            "parseval": "tool defaults",
            "sqleq": {"engine": SQLEQ_ENGINE, "seed": SQLEQ_SEED, "trials": SQLEQ_TRIALS, "rows": SQLEQ_ROWS},
            "tool_wall_seconds": SQLEQ_TIMEOUT,
        },
        "repeats": args.repeats,
        "summary": summarize(samples, cases),
        "samples": samples,
    }
    output = json.dumps(report, indent=2) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
