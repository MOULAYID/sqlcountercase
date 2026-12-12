import sqlite3
from collections import Counter

import pytest

from queryproof import Column, ComparisonVerdict, Schema, SQLiteLimits, Table, compare_selects
from queryproof import sqlite_adapter

COUNT_ALL = "SELECT COUNT(*) FROM observations"
COUNT_PRESENT = "SELECT COUNT(value) FROM observations"
VALUES = "SELECT value FROM observations"


@pytest.fixture
def schema():
    return Schema((Table("observations", (Column("value", nullable=True),)),))


def test_counterexample_retains_complete_immutable_evidence(schema):
    rows = [(None,), (1,), (1,)]
    result = compare_selects(schema, {"observations": rows}, COUNT_ALL, COUNT_PRESENT)
    rows.append((2,))

    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.diagnostic is None
    evidence = result.evidence
    assert evidence is not None
    assert evidence.schema is schema
    assert evidence.fixture == {"observations": ((None,), (1,), (1,))}
    assert (evidence.left_sql, evidence.right_sql) == (COUNT_ALL, COUNT_PRESENT)
    assert evidence.left.rows == ((3,),)
    assert evidence.right.rows == ((2,),)
    assert evidence.left.engine_version == evidence.right.engine_version == sqlite3.sqlite_version
    with pytest.raises(TypeError):
        evidence.fixture["observations"] = ()


@pytest.mark.parametrize(
    ("left", "right", "rows", "expected"),
    [
        (VALUES, "SELECT DISTINCT value FROM observations", [(None,), (None,)],
         ComparisonVerdict.COUNTEREXAMPLE_FOUND),
        (VALUES, "SELECT value, NULL FROM observations", [],
         ComparisonVerdict.COUNTEREXAMPLE_FOUND),
        (COUNT_ALL, COUNT_PRESENT, [(1,), (2,)], ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND),
        ("SELECT DISTINCT value FROM observations", VALUES, [(1,), (2,)],
         ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND),
        (VALUES, "SELECT value FROM observations WHERE value IS NOT NULL", [],
         ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND),
    ],
    ids=["duplicate-difference", "empty-arity-difference", "same-on-fixture",
         "same-bag", "both-empty"],
)
def test_verdict_uses_result_bags_and_arity(schema, left, right, rows, expected):
    result = compare_selects(schema, {"observations": rows}, left, right)
    assert result.verdict is expected
    assert result.evidence is not None
    assert result.diagnostic is None


def test_loads_once_and_refreshes_allowed_tables_for_the_right_query(schema, monkeypatch):
    other = Table("other", (Column("value", nullable=True),))
    connect = sqlite3.connect
    connections = []
    statements = []

    def trace_connection(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connections.append(connection)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", trace_connection)
    result = compare_selects(
        Schema((*schema.tables, other)),
        {"observations": [(1,), (None,)], "other": [(None,), (1,)]},
        VALUES,
        "SELECT value FROM other",
    )
    assert result.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
    assert result.evidence is not None
    assert Counter(result.evidence.left.rows) == Counter(result.evidence.right.rows)
    assert len(connections) == 1
    assert sum(statement.startswith("CREATE TABLE") for statement in statements) == 2
    assert sum(statement.startswith("INSERT INTO") for statement in statements) == 4
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connections[0].execute("SELECT 1")


def test_changes_to_input_between_queries_cannot_change_the_fixture(schema, monkeypatch):
    rows = [(None,)]
    read = sqlite_adapter._read_result

    def read_then_mutate(connection, query, limits):
        result = read(connection, query, limits)
        if query.sql == COUNT_ALL:
            rows.append((1,))
        return result

    monkeypatch.setattr(sqlite_adapter, "_read_result", read_then_mutate)
    result = compare_selects(schema, {"observations": rows}, COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.evidence is not None
    assert result.evidence.fixture["observations"] == ((None,),)
    assert result.evidence.left.rows == ((1,),)
    assert result.evidence.right.rows == ((0,),)


@pytest.mark.parametrize("side", ["left", "right"])
def test_unsupported_side_is_reported_before_either_query_runs(schema, monkeypatch, side):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("both SELECTs must be admitted before connecting")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unexpected_connection)
    unsupported = "SELECT value FROM missing"
    left, right = (unsupported, VALUES) if side == "left" else (VALUES, unsupported)
    result = compare_selects(schema, {"observations": []}, left, right)
    assert result.verdict is ComparisonVerdict.UNSUPPORTED
    assert result.evidence is None
    assert result.diagnostic is not None
    assert (result.diagnostic.stage, result.diagnostic.side) == ("admission", side)


def test_invalid_fixture_returns_diagnostic(schema, monkeypatch):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("fixture must be valid before connecting")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unexpected_connection)
    result = compare_selects(schema, {"observations": [(True,)]}, COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.INVALID_FIXTURE
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.stage == "fixture"
    assert "signed 64-bit" in result.diagnostic.message


@pytest.mark.parametrize(
    ("limits", "stage", "limit"),
    [
        (SQLiteLimits(max_schema_name_chars=1), "preflight", "max_schema_name_chars"),
        (SQLiteLimits(max_fixture_rows=1), "fixture", "max_fixture_rows"),
        (SQLiteLimits(max_result_rows=1), "execution", "max_result_rows"),
    ],
)
def test_resource_limits_yield_inconclusive_without_partial_observations(schema, limits, stage, limit):
    result = compare_selects(schema, {"observations": [(1,), (2,)]}, COUNT_ALL, VALUES, limits=limits)
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.evidence is None
    assert result.diagnostic is not None
    assert (result.diagnostic.stage, result.diagnostic.limit) == (stage, limit)


def test_both_queries_share_one_deadline(schema, monkeypatch):
    now = 0.0
    completed = []
    read = sqlite_adapter._read_result

    def read_then_advance(connection, query, limits):
        nonlocal now
        result = read(connection, query, limits)
        completed.append(query.sql)
        now = 2.0
        return result

    monkeypatch.setattr(sqlite_adapter, "monotonic", lambda: now)
    monkeypatch.setattr(sqlite_adapter, "_read_result", read_then_advance)
    result = compare_selects(
        schema, {"observations": [(None,)]}, COUNT_ALL, COUNT_PRESENT,
        limits=SQLiteLimits(timeout_seconds=1),
    )
    assert completed == [COUNT_ALL]
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "timeout_seconds"


def test_right_execution_error_discards_left_observation_and_closes(schema, monkeypatch):
    read = sqlite_adapter._read_result
    calls = []

    def fail_right(connection, query, limits):
        calls.append(connection)
        if query.sql == COUNT_PRESENT:
            raise sqlite3.OperationalError("simulated failure")
        return read(connection, query, limits)

    monkeypatch.setattr(sqlite_adapter, "_read_result", fail_right)
    result = compare_selects(schema, {"observations": []}, COUNT_ALL, COUNT_PRESENT)
    assert len(calls) == 2 and calls[0] is calls[1]
    assert result.verdict is ComparisonVerdict.EXECUTION_ERROR
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.stage == "execution"
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        calls[0].execute("SELECT 1")
