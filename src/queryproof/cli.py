"""Run bounded SQL comparisons and replay version 1 witnesses."""

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from .dbt import _read_compiled_model
from ._reports import compare_report, replay_report
from .generated_sql import _read_sql_artifact, _validate_generated_report
from .search import SearchBudget
from .sqlite_adapter import SQLiteLimits
from .witness import _DEFAULT_MAX_BYTES, _decode_schema, _reject_constant, _unique_members

_SCHEMA_MAX_BYTES = 1024 * 1024


def _read_bounded(path: Path, maximum: int) -> bytes:
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def _integer_domain(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(cell) for cell in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected comma-separated integers") from error


def _compare(args: argparse.Namespace) -> tuple[dict, int]:
    return _compare_queries(args, args.left, args.right)


def _compare_dbt(args: argparse.Namespace) -> tuple[dict, int]:
    queries, digests = {}, {}
    for role, path in (("baseline", args.baseline_manifest), ("candidate", args.candidate_manifest)):
        try:
            queries[role], digests[role] = _read_compiled_model(path, args.model)
        except ValueError as error:
            raise ValueError(f"{role} manifest: {error}") from error
    report, status = _compare_queries(args, queries["baseline"], queries["candidate"])
    report["dbt"] = {
        "model": args.model,
        "baseline_manifest_sha256": digests["baseline"],
        "candidate_manifest_sha256": digests["candidate"],
    }
    return report, status


def _compare_queries(args: argparse.Namespace, left: str, right: str) -> tuple[dict, int]:
    budget = SearchBudget(max_fixtures=args.max_fixtures, timeout_seconds=args.timeout_seconds)
    if not 0 <= args.max_rows_per_table <= SQLiteLimits().max_fixture_rows:
        raise ValueError("max_rows_per_table must be between 0 and 10000")
    _, declaration = _read_schema_json(args.schema)
    schema = _decode_schema(declaration)
    report, status = compare_report(
        schema, left, right, budget=budget, max_rows_per_table=args.max_rows_per_table,
        integer_domain=args.integer_domain,
    )
    _write_witness(report, args.witness_out)
    return report, status


def _read_schema_json(path: Path) -> tuple[bytes, object]:
    data = _read_bounded(path, _SCHEMA_MAX_BYTES)
    if len(data) > _SCHEMA_MAX_BYTES:
        raise ValueError("schema exceeds the 1 MiB input limit")
    try:
        return data, json.loads(
            data.decode("utf-8"), object_pairs_hook=_unique_members, parse_constant=_reject_constant
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("malformed UTF-8 schema JSON") from error


def _write_witness(report: dict, path: Path | None) -> None:
    if "witness" in report and path is not None:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(report["witness"], separators=(",", ":")))


def _validate_generated(args: argparse.Namespace) -> tuple[dict, int]:
    baseline, baseline_digest = _read_sql_artifact(args.baseline, "baseline")
    candidate, candidate_digest = _read_sql_artifact(
        args.candidate, "candidate", fenced=args.candidate_format == "fenced",
    )
    raw_schema, schema = _read_schema_json(args.schema)
    budget = SearchBudget(max_fixtures=args.max_fixtures, timeout_seconds=args.timeout_seconds)
    settings = {
        "max_fixtures": budget.max_fixtures,
        "timeout_seconds": budget.timeout_seconds,
        "max_rows_per_table": args.max_rows_per_table,
        "integer_domain": args.integer_domain,
    }
    report, status = _validate_generated_report({
        "schema": schema, "left": baseline, "right": candidate, **settings,
    })
    report["validation"] = {
        "baseline_sha256": baseline_digest,
        "candidate_sha256": candidate_digest,
        "candidate_sql_sha256": hashlib.sha256(candidate.encode("utf-8")).hexdigest(),
        "candidate_format": args.candidate_format,
        "schema_sha256": hashlib.sha256(raw_schema).hexdigest(),
        "sqlite_version": sqlite3.sqlite_version,
        "search": settings,
    }
    _write_witness(report, args.witness_out)
    return report, status


def _replay(args: argparse.Namespace) -> tuple[dict, int]:
    limits = SQLiteLimits(timeout_seconds=args.timeout_seconds)
    return replay_report(_read_bounded(args.witness, _DEFAULT_MAX_BYTES), limits=limits)


def _add_search_arguments(compare: argparse.ArgumentParser) -> None:
    compare.add_argument("--schema", required=True, type=Path, help="Path to a JSON schema declaration")
    compare.add_argument("--max-fixtures", type=int, default=SearchBudget().max_fixtures,
                         help="Maximum fixture comparisons (default: %(default)s)")
    compare.add_argument("--timeout-seconds", type=float, default=SearchBudget().timeout_seconds,
                         help="Overall search timeout (default: %(default)s seconds)")
    compare.add_argument("--max-rows-per-table", type=int, default=2,
                         help="Row bound for each generated table (default: %(default)s)")
    compare.add_argument("--integer-domain", type=_integer_domain, default=(-1, 0, 1),
                         help="Comma-separated integers, e.g. --integer-domain=-1,0,1,7")
    compare.add_argument("--witness-out", type=Path, help="Write a standalone witness to a new file")


def main(argv: list[str] | None = None) -> int:
    """Write a JSON result and return the documented process exit status."""
    parser = argparse.ArgumentParser(prog="queryproof", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("compare", help="Search generated fixtures", allow_abbrev=False)
    _add_search_arguments(compare)
    compare.add_argument("--left", required=True, help="Reference SELECT as SQL text")
    compare.add_argument("--right", required=True, help="Candidate SELECT as SQL text")
    compare.set_defaults(run=_compare)

    dbt = commands.add_parser("dbt-compare", help="Compare a compiled dbt model", allow_abbrev=False)
    _add_search_arguments(dbt)
    dbt.add_argument("--baseline-manifest", required=True, type=Path, help="Baseline dbt manifest.json")
    dbt.add_argument("--candidate-manifest", required=True, type=Path, help="Candidate dbt manifest.json")
    dbt.add_argument("--model", required=True, help="Full unique ID shared by both model nodes")
    dbt.set_defaults(run=_compare_dbt)

    generated = commands.add_parser(
        "validate-generated", help="Validate generated SQL against a reviewed baseline", allow_abbrev=False
    )
    _add_search_arguments(generated)
    generated.add_argument("--baseline", required=True, type=Path, help="Reviewed baseline SQL file")
    generated.add_argument("--candidate", required=True, type=Path, help="Generated SQL artifact")
    generated.add_argument("--candidate-format", choices=("sql", "fenced"), default="sql",
                           help="Raw SQL or one SQL code fence (default: %(default)s)")
    generated.set_defaults(run=_validate_generated, timeout_seconds=2)

    replay = commands.add_parser("replay", help="Confirm a saved witness", allow_abbrev=False)
    replay.add_argument("witness", type=Path, help="Path to a version 1 witness JSON file")
    replay.add_argument("--timeout-seconds", type=float, default=SQLiteLimits().timeout_seconds,
                        help="Replay timeout (default: %(default)s seconds)")
    replay.set_defaults(run=_replay)

    server = commands.add_parser("serve", help="Serve the loopback HTTP API", allow_abbrev=False)
    server.add_argument("--port", type=int, default=8765, help="Local port (default: %(default)s)")
    commands.add_parser("mcp", help="Serve comparison and replay tools over stdio", allow_abbrev=False)

    args = parser.parse_args(argv)
    if args.command == "mcp":
        try:
            from .mcp_server import serve_mcp
        except ModuleNotFoundError as error:
            if error.name != "mcp":
                raise
            print("Install queryproof[mcp] to run the MCP server.", file=sys.stderr)
            return 2
        return serve_mcp()
    if args.command == "serve":
        from .api import serve

        if not 0 <= args.port <= 65535:
            parser.error("--port must be between 0 and 65535")
        return serve(args.port)
    try:
        report, status = args.run(args)
    except OSError as error:
        report, status = {"verdict": "IO_ERROR", "message": str(error)}, 2
    except ValueError as error:
        report, status = {"verdict": "INVALID_INPUT", "message": str(error)}, 2
    print(json.dumps(report, separators=(",", ":")))
    return status
