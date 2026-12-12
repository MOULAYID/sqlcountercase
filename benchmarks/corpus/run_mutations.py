"""Measure detection of deterministic single edits to corpus SELECTs."""

import argparse
import json
import sqlite3
from itertools import chain
from pathlib import Path

from queryproof import (
    Column, ColumnType, ComparisonVerdict, ForeignKey, Schema, SearchBudget, Table,
    generate_edge_fixtures, generate_fixtures, search_fixtures,
)

from benchmarks.corpus.run_competitors import replay_tables
from benchmarks.corpus.run_oracles import CORPUS_PATH, corpus_digest


# Seed ID, operator, exact original fragment, replacement. One edit per mutant.
EDITS = (
    ("count-nonnull-filter", "count-star", "COUNT(value)", "COUNT(*)"),
    ("count-nonnull-filter", "count-other-column", "COUNT(value)", "COUNT(marker)"),
    ("de-morgan-three-valued", "boolean-connector", " OR ", " AND "),
    ("de-morgan-three-valued", "remove-negation", "NOT (", "("),
    ("reversed-signed-comparison", "include-boundary", "0 < value", "0 <= value"),
    ("reversed-signed-comparison", "guard-negative-marker", "0 < value",
     "0 < value AND (marker IS NULL OR marker >= 0)"),
    ("reversed-signed-comparison", "exclude-seven", "0 < value", "0 < value AND value <> 7"),
    ("distinct-on-primary-key", "drop-distinct-key", "SELECT DISTINCT ", "SELECT "),
    ("foreign-key-join-with-null-guard", "outer-join", " JOIN ", " LEFT JOIN "),
    ("null-rejecting-left-join", "drop-null-guard", " WHERE c.id IS NOT NULL", ""),
    ("inner-join-commutation", "join-wrong-column", "a.k = b.k", "a.value = b.k"),
    ("inner-join-commutation", "add-distinct", "SELECT ", "SELECT DISTINCT "),
    ("is-null-partition", "drop-null-branch", "value IS NULL OR ", ""),
    ("is-null-partition", "replace-null-projection", "value, NULL", "value, 0"),
    ("is-null-partition", "drop-exhaustive-filter", " WHERE value IS NULL OR value IS NOT NULL", ""),
)

EQUIVALENT_CONTROLS = {
    "drop-distinct-key": "The projected primary key is unique and non-NULL.",
    "drop-exhaustive-filter": "IS NULL and IS NOT NULL partition all rows.",
}
AUDIT_FIXTURES = {"exclude-seven": {"items": [(7, None)]}}
DOMAIN = (-1, 0, 1)
ROW_BOUND = 1
# The largest pool is under 100 fixtures. Keep headroom for corpus additions
# while still exposing budget hits as failures of the benchmark protocol.
BUDGET = SearchBudget(max_fixtures=256, timeout_seconds=30)


def generate_mutations(corpus):
    seeds = {case["id"]: case for case in corpus["cases"] if case["label"] == "equivalent"}
    for seed, operator, original, replacement in EDITS:
        case = seeds[seed]
        sql = case["queries"]["left"]["sql"]
        if sql.count(original) != 1 or original == replacement:
            raise ValueError(f"{operator} requires exactly one changing edit in {seed}")
        yield {
            "id": f"{seed}/{operator}",
            "seed": seed,
            "operator": operator,
            "schema": case["schema"],
            "queries": {"left": {"sql": sql}, "right": {"sql": sql.replace(original, replacement, 1)}},
        }


def _schema(declaration):
    return Schema(tuple(
        Table(
            table["name"],
            tuple(Column(c["name"], c["nullable"], ColumnType(c["type"])) for c in table["columns"]),
            primary_key=table["primary_key"],
            foreign_keys=tuple(ForeignKey(**key) for key in table["foreign_keys"]),
        )
        for table in declaration["tables"]
    ))


def _unique_fixtures(fixtures):
    seen = set()
    for fixture in fixtures:
        signature = tuple(sorted(fixture.items()))
        if signature not in seen:
            seen.add(signature)
            yield fixture


def _search(schema, declaration, mutation, fixtures):
    decision = search_fixtures(
        schema, fixtures, mutation["queries"]["left"]["sql"], mutation["queries"]["right"]["sql"],
        budget=BUDGET,
    )
    record = {"verdict": str(decision.verdict), "fixtures_checked": decision.fixtures_checked}
    if decision.diagnostic is not None:
        record["diagnostic"] = {
            "message": decision.diagnostic.message, "limit": decision.diagnostic.limit,
        }
    if decision.verdict == ComparisonVerdict.COUNTEREXAMPLE_FOUND:
        replay = replay_tables(declaration, mutation, decision.evidence.fixture)
        if not replay["diverges"]:
            raise ValueError(f"independent replay disagreed for {mutation['id']}")
        record["witness_fixture"] = replay["fixture"]
    return record


def summarize(records):
    known = [record for record in records if record["classification"] == "inequivalent"]
    summary = {
        "equivalent_controls": [r["id"] for r in records if r["classification"] == "equivalent_control"],
        "unclassified_survivors": [
            r["id"] for r in records if r["classification"] == "unclassified_survivor"
        ],
    }
    for tier in ("authored", "augmented"):
        detected = sum("witness_fixture" in record[tier] for record in known)
        summary[tier] = {
            "detected": detected,
            "confirmed_inequivalent": len(known),
            "detection_rate": detected / len(known) if known else None,
            "survivors": [record["id"] for record in known if "witness_fixture" not in record[tier]],
        }
    return summary


def build_report(corpus):
    pools = {}
    for name, declaration in corpus["schemas"].items():
        schema = _schema(declaration)
        authored = tuple(_unique_fixtures(
            {
                table: tuple(tuple(None if cell is None else int(cell) for cell in row) for row in rows)
                for table, rows in case["fixture"].items()
            }
            for case in corpus["cases"] if case["schema"] == name
        ))
        augmented = tuple(_unique_fixtures(chain(
            authored, generate_edge_fixtures(schema),
            generate_fixtures(schema, max_rows_per_table=ROW_BOUND, integer_domain=DOMAIN),
        )))
        pools[name] = (schema, authored, augmented)

    records = []
    for mutation in generate_mutations(corpus):
        declaration = corpus["schemas"][mutation["schema"]]
        schema, authored, augmented = pools[mutation["schema"]]
        record = {**mutation}
        for tier, fixtures in (("authored", authored), ("augmented", augmented)):
            record[tier] = _search(schema, declaration, mutation, fixtures)
            if record[tier]["verdict"] not in {
                ComparisonVerdict.COUNTEREXAMPLE_FOUND, ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND,
            }:
                raise ValueError(f"{mutation['id']} failed in {tier}: {record[tier]}")
        operator = mutation["operator"]
        if operator in EQUIVALENT_CONTROLS:
            if "witness_fixture" in record["augmented"]:
                raise ValueError(f"equivalent control diverged: {mutation['id']}")
            record.update(classification="equivalent_control", rationale=EQUIVALENT_CONTROLS[operator])
        elif "witness_fixture" in record["augmented"]:
            record["classification"] = "inequivalent"
        elif operator in AUDIT_FIXTURES:
            replay = replay_tables(declaration, mutation, AUDIT_FIXTURES[operator])
            if not replay["diverges"]:
                raise ValueError(f"survivor audit did not diverge: {mutation['id']}")
            record.update(classification="inequivalent", audit_witness_fixture=replay["fixture"])
        else:
            record["classification"] = "unclassified_survivor"
        records.append(record)

    return {
        "format": "queryproof.benchmark-mutations",
        "version": "1",
        "corpus_sha256": corpus_digest(corpus),
        "sqlite_version": sqlite3.sqlite_version,
        "generation": {
            "integer_domain": list(DOMAIN), "max_generated_rows_per_table": ROW_BOUND,
            "max_fixtures": BUDGET.max_fixtures, "timeout_seconds": BUDGET.timeout_seconds,
        },
        "fixture_counts": {
            name: {"authored": len(authored), "augmented": len(augmented)}
            for name, (_, authored, augmented) in pools.items()
        },
        "summary": summarize(records),
        "mutations": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH, help="Corpus manifest (defaults to version 1)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    output = json.dumps(build_report(corpus), indent=2) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
