"""Run a trusted corpus directly on independent native SQL engines."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from graphlib import TopologicalSorter
from pathlib import Path

import duckdb

CORPUS_PATH = Path(__file__).with_name("cases-v1.json")
SIDES = ("left", "right")


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def table_definitions(engine, schema):
    """Yield the schema's tables and native DDL in parent-first order."""
    tables = {table["name"].lower(): table for table in schema["tables"]}
    dependencies = {
        name: [key["references_table"].lower() for key in table["foreign_keys"]]
        for name, table in tables.items()
    }
    column_type = "INTEGER" if engine == "sqlite" else "BIGINT"
    for name in TopologicalSorter(dependencies).static_order():
        table = tables[name]
        definitions = []
        for column in table["columns"]:
            nullability = "" if column["nullable"] else " NOT NULL"
            definitions.append(f"{_quote(column['name'])} {column_type}{nullability}")
        if table["primary_key"] is not None:
            definitions.append(f"PRIMARY KEY ({_quote(table['primary_key'])})")
        for key in table["foreign_keys"]:
            parent = tables[key["references_table"].lower()]
            definitions.append(
                f"FOREIGN KEY ({_quote(key['column'])}) "
                f"REFERENCES {_quote(parent['name'])} ({_quote(parent['primary_key'])})"
            )
        suffix = " WITHOUT ROWID" if engine == "sqlite" and table["primary_key"] else ""
        yield table, f"CREATE TABLE {_quote(table['name'])} ({', '.join(definitions)}){suffix}"


def _load_fixture(connection, engine, schema, fixture):
    if engine == "sqlite":
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise ValueError("SQLite foreign key enforcement is unavailable")
    for table, ddl in table_definitions(engine, schema):
        connection.execute(ddl)
        rows = [
            tuple(None if cell is None else int(cell) for cell in row)
            for row in fixture[table["name"]]
        ]
        if rows:
            parameters = ", ".join("?" for _ in table["columns"])
            connection.executemany(f"INSERT INTO {_quote(table['name'])} VALUES ({parameters})", rows)
    if engine == "sqlite":
        connection.commit()
        connection.execute("PRAGMA query_only = ON")


def _observe(connection, sql):
    cursor = connection.execute(sql)
    arity = len(cursor.description)
    column_types = [str(column[1]) if column[1] is not None else None for column in cursor.description]
    rows = []
    for row in cursor.fetchall():
        if len(row) != arity:
            raise ValueError("engine row width differs from result metadata")
        cells = []
        for cell in row:
            if cell is None:
                cells.append(None)
            elif type(cell) is int and -(2**63) <= cell < 2**63:
                cells.append(str(cell))
            else:
                raise ValueError("engine returned a cell outside the signed integer/NULL domain")
        rows.append(cells)
    return {"arity": arity, "rows": rows, "column_types": column_types}


def observation_key(observation):
    """Compare positional row bags independently of engine metadata and row order."""
    return observation["arity"], Counter(map(tuple, observation["rows"]))


def run_case(engine, schema, case):
    stage = "setup"
    try:
        connection = (
            sqlite3.connect(":memory:") if engine == "sqlite"
            else duckdb.connect(":memory:", config={"threads": 1, "enable_external_access": False})
        )
        with closing(connection):
            _load_fixture(connection, engine, schema, case["fixture"])
            observations = {}
            for side in SIDES:
                stage = side
                observations[side] = _observe(connection, case["queries"][side]["sql"])
    except (sqlite3.Error, duckdb.Error, ValueError) as error:
        return {"error": {"stage": stage, "message": str(error)}}

    left, right = (observation_key(observations[side]) for side in SIDES)
    label = "equivalent" if left == right else "inequivalent"
    return {
        "observations": observations,
        "observed_label": label,
        "matches_hand_label": label == case["label"],
        "matches_expected": all(
            observation_key(observations[side]) == observation_key(case["queries"][side]["expected"])
            for side in SIDES
        ),
    }


def build_report(corpus):
    """Run each engine independently on all cases, then compare observations."""
    cases = {case["id"]: {"label": case["label"]} for case in corpus["cases"]}
    for engine in ("sqlite", "duckdb"):
        for case in corpus["cases"]:
            cases[case["id"]][engine] = run_case(engine, corpus["schemas"][case["schema"]], case)
    for record in cases.values():
        sqlite_observations = record["sqlite"].get("observations")
        duckdb_observations = record["duckdb"].get("observations")
        record["same_observations"] = None
        if sqlite_observations is not None and duckdb_observations is not None:
            record["same_observations"] = all(
                observation_key(sqlite_observations[side]) == observation_key(duckdb_observations[side])
                for side in SIDES
            )

    return {
        "format": "queryproof.benchmark-oracles",
        "version": "1",
        "corpus_version": corpus["version"],
        "corpus_sha256": corpus_digest(corpus),
        "engine_versions": {"sqlite": sqlite3.sqlite_version, "duckdb": duckdb.__version__},
        "cases": cases,
    }


def corpus_digest(corpus):
    canonical = json.dumps(corpus, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def report_passed(report):
    return all(
        case["same_observations"]
        and all(
            case[engine].get("matches_expected") and case[engine].get("matches_hand_label")
            for engine in ("sqlite", "duckdb")
        )
        for case in report["cases"].values()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus", type=Path, default=CORPUS_PATH,
        help="trusted local corpus only; its SQL runs directly in the native engines",
    )
    parser.add_argument("--output", type=Path, help="Save the JSON report to this file")
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    report = build_report(corpus)
    output = json.dumps(report, indent=2) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")
    return 0 if report_passed(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
