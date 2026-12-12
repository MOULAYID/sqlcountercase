"""Validate hand-authored labels and observations in the SQLite corpus."""

import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from queryproof import (
    Column,
    ColumnType,
    ComparisonVerdict,
    ForeignKey,
    ReplayVerdict,
    Schema,
    SearchBudget,
    Table,
    compare_selects,
    generate_fixtures,
    replay_witness,
    search_fixtures,
)

ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "benchmarks/corpus/cases-v1.json").read_text(encoding="utf-8"))
CASES = CORPUS["cases"]


@pytest.fixture(scope="module")
def schemas():
    return {
        name: Schema(tuple(
            Table(
                table["name"],
                tuple(
                    Column(column["name"], column["nullable"], ColumnType(column["type"]))
                    for column in table["columns"]
                ),
                primary_key=table["primary_key"],
                foreign_keys=tuple(ForeignKey(**key) for key in table["foreign_keys"]),
            )
            for table in declaration["tables"]
        ))
        for name, declaration in CORPUS["schemas"].items()
    }


@pytest.fixture(scope="module")
def witness_validator():
    schema = json.loads((ROOT / "docs/witness-v1.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def decode_rows(rows):
    return [tuple(None if cell is None else int(cell) for cell in row) for row in rows]


def witness_shape(case):
    return {
        "format": "queryproof.witness",
        "version": "1",
        "engine": {"name": CORPUS["dialect"], "version": sqlite3.sqlite_version},
        "schema": CORPUS["schemas"][case["schema"]],
        "fixture": case["fixture"],
        "queries": case["queries"],
    }


def test_corpus_metadata_and_labels(schemas):
    assert CORPUS["format"] == "queryproof.benchmark-corpus"
    assert CORPUS["version"] == "1"
    assert CORPUS["license"] == "Apache-2.0"
    assert CORPUS["dialect"] == "sqlite"
    assert CORPUS["result_semantics"] == "unordered-positional-bag"
    assert Counter(case["label"] for case in CASES) == {"equivalent": 8, "inequivalent": 8}
    assert len({case["id"] for case in CASES}) == len(CASES)
    assert set(schemas) == {case["schema"] for case in CASES}
    for case in CASES:
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", case["id"])
        assert case["rationale"].strip()
        assert case["tags"] and len(set(case["tags"])) == len(case["tags"])


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_sqlite_observations_match_hand_labeled_fixture(case, schemas, witness_validator):
    witness_validator.validate(witness_shape(case))
    left = case["queries"]["left"]
    right = case["queries"]["right"]
    expected_left = (left["expected"]["arity"], Counter(decode_rows(left["expected"]["rows"])))
    expected_right = (right["expected"]["arity"], Counter(decode_rows(right["expected"]["rows"])))
    inequivalent = case["label"] == "inequivalent"
    assert (expected_left != expected_right) == inequivalent
    result = compare_selects(
        schemas[case["schema"]],
        {name: decode_rows(rows) for name, rows in case["fixture"].items()},
        left["sql"],
        right["sql"],
    )
    expected_verdict = (
        ComparisonVerdict.COUNTEREXAMPLE_FOUND if inequivalent else ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
    )
    assert result.verdict is expected_verdict
    assert result.evidence is not None
    assert (result.evidence.left.arity, Counter(result.evidence.left.rows)) == expected_left
    assert (result.evidence.right.arity, Counter(result.evidence.right.rows)) == expected_right


@pytest.mark.parametrize("case", [c for c in CASES if c["label"] == "inequivalent"],
                         ids=lambda case: case["id"])
def test_inequivalent_labels_replay_as_version_one_witnesses(case):
    result = replay_witness(json.dumps(witness_shape(case)))
    assert result.verdict is ReplayVerdict.CONFIRMED


@pytest.mark.parametrize("case", [c for c in CASES if c["label"] == "equivalent"],
                         ids=lambda case: case["id"])
def test_equivalent_controls_exhaust_a_small_fixture_domain(case, schemas):
    schema = schemas[case["schema"]]
    search = search_fixtures(
        schema,
        generate_fixtures(schema, max_rows_per_table=1, integer_domain=(0, 1)),
        case["queries"]["left"]["sql"],
        case["queries"]["right"]["sql"],
        budget=SearchBudget(max_fixtures=40),
    )
    assert search.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
    assert search.fixtures_checked == {"values": 10, "keys": 33, "bags": 40}[case["schema"]]
