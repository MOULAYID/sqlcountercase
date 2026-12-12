import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from queryproof import (
    Column,
    ForeignKey,
    ReplayVerdict,
    Schema,
    SQLiteLimits,
    Table,
    UnsupportedWitnessVersion,
    WitnessError,
    WitnessSizeExceeded,
    compare_selects,
    dumps_witness,
    loads_witness,
    replay_witness,
)
from queryproof import sqlite_adapter

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def document():
    artifact = json.loads((ROOT / "examples/count_null.witness.json").read_text(encoding="utf-8"))
    artifact["engine"]["version"] = sqlite3.sqlite_version
    return artifact


def test_round_trip_preserves_keys_integer_bounds_and_duplicates():
    lower, upper = -(2**63), 2**63 - 1
    parent = Table("Parent", (Column("Id", nullable=False),), primary_key="ID")
    child = Table(
        "Child", (Column("Parent_Id", nullable=True), Column("Value", nullable=True)),
        foreign_keys=(ForeignKey("parent_id", "PARENT"),),
    )
    evidence = compare_selects(
        Schema((child, parent)),
        {"Child": [(lower, upper), (lower, upper), (upper, lower), (None, None)],
         "Parent": [(lower,), (upper,)]},
        "SELECT value FROM child",
        "SELECT DISTINCT value FROM child",
    ).evidence
    assert evidence is not None
    encoded = dumps_witness(evidence)
    wire = json.loads(encoded)
    wire_schema = json.loads((ROOT / "docs/witness-v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(wire_schema).validate(wire)
    assert wire["fixture"]["Parent"] == [[str(lower)], [str(upper)]]
    assert wire["queries"]["left"]["expected"]["rows"].count([str(upper)]) == 2
    decoded = loads_witness(encoded.encode("utf-8"))
    assert decoded.expected == evidence
    assert dumps_witness(decoded) == encoded
    assert replay_witness(decoded).verdict is ReplayVerdict.CONFIRMED
    with pytest.raises(TypeError):
        decoded.expected.fixture["Parent"] = ()


def test_replays_example_from_json_bytes(document):
    result = replay_witness(json.dumps(document).encode("utf-8"))
    assert result.verdict is ReplayVerdict.CONFIRMED
    assert result.mismatched_sides == ()
    assert result.actual is not None
    assert result.actual.left.rows == ((1,),)
    assert result.actual.right.rows == ((0,),)


@pytest.mark.parametrize("change", ["matching-observations", "mixed-engine-versions"])
def test_writer_rejects_non_witness_evidence(document, change):
    evidence = loads_witness(json.dumps(document)).expected
    right = evidence.left if change == "matching-observations" else replace(
        evidence.right, engine_version="0.0.0"
    )
    with pytest.raises(WitnessError):
        dumps_witness(replace(evidence, right=right))


def test_zero_rows_can_confirm_an_arity_only_counterexample():
    schema = Schema((Table("t", (Column("value", nullable=True),)),))
    comparison = compare_selects(schema, {"t": []}, "SELECT value FROM t", "SELECT value, NULL FROM t")
    assert comparison.evidence is not None
    result = replay_witness(dumps_witness(comparison.evidence))
    assert result.verdict is ReplayVerdict.CONFIRMED
    assert result.actual is not None
    assert result.actual.left.rows == result.actual.right.rows == ()
    assert (result.actual.left.arity, result.actual.right.arity) == (1, 2)


def test_expected_row_order_is_ignored_but_duplicate_counts_are_checked(document):
    document["fixture"]["observations"] = [[None], ["1"], [None]]
    document["queries"] = {
        "left": {"sql": "SELECT value FROM observations",
                 "expected": {"arity": 1, "rows": [["1"], [None], [None]]}},
        "right": {"sql": "SELECT DISTINCT value FROM observations",
                  "expected": {"arity": 1, "rows": [["1"], [None]]}},
    }
    assert replay_witness(json.dumps(document)).verdict is ReplayVerdict.CONFIRMED
    document["queries"]["left"]["expected"]["rows"].append([None])
    result = replay_witness(json.dumps(document))
    assert result.verdict is ReplayVerdict.OBSERVATION_MISMATCH
    assert result.mismatched_sides == ("left",)


@pytest.mark.parametrize(
    ("fixture", "expected_sides", "rows"),
    [
        ([[None], ["5"]], ("left", "right"), (((2,),), ((1,),))),
        ([["5"]], ("right",), (((1,),), ((1,),))),
    ],
    ids=["different-divergence", "convergence"],
)
def test_replay_requires_recorded_observations(document, fixture, expected_sides, rows):
    document["fixture"]["observations"] = fixture
    result = replay_witness(json.dumps(document))
    assert result.verdict is ReplayVerdict.OBSERVATION_MISMATCH
    assert result.mismatched_sides == expected_sides
    assert result.actual is not None
    assert (result.actual.left.rows, result.actual.right.rows) == rows


def test_replay_observations_are_bound_to_their_query_side(document):
    queries = document["queries"]
    queries["left"]["expected"], queries["right"]["expected"] = (
        queries["right"]["expected"], queries["left"]["expected"]
    )
    result = replay_witness(json.dumps(document))
    assert result.verdict is ReplayVerdict.OBSERVATION_MISMATCH
    assert result.mismatched_sides == ("left", "right")


def test_valid_recorded_arity_can_mismatch_actual_arity(document):
    document["queries"]["left"]["expected"] = {"arity": 2, "rows": [["1", None]]}
    result = replay_witness(json.dumps(document))
    assert result.verdict is ReplayVerdict.OBSERVATION_MISMATCH
    assert result.mismatched_sides == ("left",)


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff", b"\xef\xbb\xbf{}", "{",
        '{"format":"queryproof.witness","version":"2","unknown":{"a":1,"a":2}}',
        '{"format":"queryproof.witness","version":"2","unknown":NaN}',
        "[" * 1500 + "]" * 1500,
    ],
    ids=["invalid-utf8", "bom", "incomplete", "duplicate-member", "nonstandard-number", "deep"],
)
def test_invalid_json_cannot_be_replayed(raw):
    with pytest.raises(WitnessError):
        loads_witness(raw)
    assert replay_witness(raw).verdict is ReplayVerdict.INVALID_WITNESS


@pytest.mark.parametrize("arity", [True, 1.0, 0, 2**53, 10**80])
def test_invalid_arity_tokens_are_rejected(document, arity):
    document["queries"]["left"]["expected"]["arity"] = arity
    with pytest.raises(WitnessError, match="observation"):
        loads_witness(json.dumps(document))


@pytest.mark.parametrize("value", [1, "-0", "00", "+1", "9223372036854775808"])
def test_invalid_or_out_of_range_cells_are_rejected(document, value):
    document["fixture"]["observations"] = [[value]]
    assert replay_witness(json.dumps(document)).verdict is ReplayVerdict.INVALID_WITNESS


def test_invalid_fixture_and_equal_recorded_bags_are_rejected(document):
    document["fixture"] = {"extra": [[None]]}
    with pytest.raises(WitnessError, match="exactly the declared table names"):
        loads_witness(json.dumps(document))
    document["fixture"] = {"observations": [[None]]}
    document["queries"]["right"]["expected"] = document["queries"]["left"]["expected"]
    with pytest.raises(WitnessError, match="must differ"):
        loads_witness(json.dumps(document))


def test_v1_rejects_unknown_nested_members(document):
    document["queries"]["left"]["expected"]["unrecognized"] = 1
    with pytest.raises(WitnessError, match="object members"):
        loads_witness(json.dumps(document))


@pytest.mark.parametrize(
    ("change", "verdict"),
    [
        ("version", ReplayVerdict.UNSUPPORTED_VERSION),
        ("query", ReplayVerdict.UNSUPPORTED_QUERY),
        ("engine-version", ReplayVerdict.ENGINE_MISMATCH),
        ("engine-name", ReplayVerdict.INVALID_WITNESS),
    ],
)
def test_replay_rejects_before_opening_sqlite(document, monkeypatch, change, verdict):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("the witness must be rejected before connecting to SQLite")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unexpected_connection)
    if change == "version":
        document["version"] = "2"
        with pytest.raises(UnsupportedWitnessVersion):
            loads_witness(json.dumps(document))
    elif change == "query":
        document["queries"]["right"]["sql"] = "SELECT 1"
        loads_witness(json.dumps(document))
    elif change == "engine-version":
        document["engine"]["version"] = "0.0.0"
    else:
        document["engine"]["name"] = "duckdb"
    result = replay_witness(json.dumps(document))
    assert result.verdict is verdict
    assert result.actual is None
    if change == "query":
        assert result.side == "right"


def test_witness_size_limit_counts_utf8_bytes(document):
    document["queries"]["left"]["sql"] += "é"
    text = json.dumps(document, ensure_ascii=False)
    with pytest.raises(WitnessSizeExceeded):
        loads_witness(text, max_bytes=len(text))
    result = replay_witness(text, max_bytes=len(text))
    assert result.verdict is ReplayVerdict.INCONCLUSIVE
    assert result.limit == "max_bytes"
    loaded = loads_witness(text, max_bytes=len(text.encode("utf-8")))
    with pytest.raises(WitnessSizeExceeded):
        dumps_witness(loaded, max_bytes=1)


def test_replay_propagates_execution_limit(document):
    result = replay_witness(json.dumps(document), limits=SQLiteLimits(max_result_rows=0))
    assert result.verdict is ReplayVerdict.INCONCLUSIVE
    assert result.limit == "max_result_rows"
    assert result.actual is None


def test_replay_reports_sqlite_failure(document, monkeypatch):
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("cannot open database")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unavailable)
    result = replay_witness(json.dumps(document))
    assert result.verdict is ReplayVerdict.EXECUTION_ERROR
    assert result.actual is None
