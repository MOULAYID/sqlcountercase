import sqlite3
from itertools import repeat

import pytest

from queryproof import (
    Column,
    ComparisonVerdict,
    Schema,
    SearchBudget,
    SQLiteLimits,
    Table,
    search_fixtures,
)
from queryproof import runner, sqlite_adapter

COUNT_ALL = "SELECT COUNT(*) FROM observations"
COUNT_PRESENT = "SELECT COUNT(value) FROM observations"
VALUES = "SELECT value FROM observations"


@pytest.fixture
def schema():
    return Schema((Table("observations", (Column("value", nullable=True),)),))


def test_search_returns_first_counterexample_and_stops_consuming(schema):
    rows = [(None,)]

    def fixtures():
        yield {"observations": [(1,)]}
        yield {"observations": rows}
        pytest.fail("search must stop consuming fixtures after the first counterexample")

    result = search_fixtures(
        schema, fixtures(), COUNT_ALL, COUNT_PRESENT, budget=SearchBudget(max_fixtures=2)
    )
    rows.append((1,))
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.fixtures_checked == 2
    assert result.diagnostic is None
    assert result.evidence is not None
    assert result.evidence.fixture["observations"] == ((None,),)
    assert result.evidence.left.rows == ((1,),)
    assert result.evidence.right.rows == ((0,),)


@pytest.mark.parametrize(("length", "cap"), [(0, 0), (0, 2), (1, 2), (2, 2)])
def test_natural_exhaustion_including_exact_budget_boundary(schema, length, cap):
    result = search_fixtures(
        schema, repeat({"observations": [(1,)]}, length), COUNT_ALL, COUNT_PRESENT,
        budget=SearchBudget(max_fixtures=cap),
    )
    assert result.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
    assert result.fixtures_checked == length
    assert result.evidence is result.diagnostic is None


@pytest.mark.parametrize("cap", [0, 2])
def test_fixture_budget_uses_one_lookahead_and_does_not_compare_it(schema, cap):
    consumed = 0

    def fixtures():
        nonlocal consumed
        while True:
            consumed += 1
            assert consumed <= cap + 1
            yield {"observations": [(None if consumed > cap else 1,)]}

    result = search_fixtures(
        schema, fixtures(), COUNT_ALL, COUNT_PRESENT, budget=SearchBudget(max_fixtures=cap)
    )
    assert consumed == cap + 1
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.fixtures_checked == cap
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "max_fixtures"


def test_queries_are_admitted_once(schema, monkeypatch):
    admit = runner.admit_select
    admitted = []

    def count_admission(sql, schema):
        admitted.append(sql)
        return admit(sql, schema)

    monkeypatch.setattr(runner, "admit_select", count_admission)
    result = search_fixtures(
        schema, repeat({"observations": [(1,)]}, 3), COUNT_ALL, COUNT_PRESENT
    )
    assert admitted == [COUNT_ALL, COUNT_PRESENT]
    assert result.fixtures_checked == 3


def test_unsupported_select_is_reported_before_consuming_input(schema):
    def fixtures():
        pytest.fail("unsupported queries must be rejected before pulling a fixture")
        yield {}

    result = search_fixtures(schema, fixtures(), COUNT_ALL, "SELECT value FROM missing")
    assert result.verdict is ComparisonVerdict.UNSUPPORTED
    assert result.fixtures_checked == 0
    assert result.diagnostic is not None
    assert result.diagnostic.side == "right"


def test_invalid_candidate_stops_search_without_counting_it(schema):
    result = search_fixtures(
        schema, [{"observations": []}, {"observations": [(True,)]}, {"observations": [(None,)]}],
        COUNT_ALL, COUNT_PRESENT,
    )
    assert result.verdict is ComparisonVerdict.INVALID_FIXTURE
    assert result.fixtures_checked == 1
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.stage == "fixture"


def test_source_failure_cannot_pass_as_exhaustion(schema):
    def fixtures():
        yield {"observations": []}
        raise RuntimeError("fixture producer failed")

    result = search_fixtures(schema, fixtures(), COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.EXECUTION_ERROR
    assert result.fixtures_checked == 1
    assert result.diagnostic is not None
    assert result.diagnostic.stage == "search"


def test_per_fixture_resource_limit_stops_search(schema):
    result = search_fixtures(
        schema, [{"observations": []}, {"observations": [(1,), (2,)]}], VALUES, VALUES,
        limits=SQLiteLimits(max_result_rows=1),
    )
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.fixtures_checked == 1
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "max_result_rows"


@pytest.mark.parametrize("exhausted", [False, True], ids=["delayed-item", "delayed-exhaustion"])
def test_timeout_during_fixture_pull_is_never_completed_search(schema, monkeypatch, exhausted):
    now = 0.0
    monkeypatch.setattr(sqlite_adapter, "monotonic", lambda: now)

    def fixtures():
        nonlocal now
        yield {"observations": []}
        now = 2.0
        if not exhausted:
            yield {"observations": []}

    result = search_fixtures(
        schema, fixtures(), COUNT_ALL, COUNT_PRESENT, budget=SearchBudget(timeout_seconds=1)
    )
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.fixtures_checked == 1
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "search_timeout_seconds"


@pytest.mark.parametrize(
    ("whole", "pair", "expected"),
    [(1, 5, "search_timeout_seconds"), (5, 1, "timeout_seconds")],
)
def test_adapter_uses_earlier_deadline_and_identifies_which_expired(
    schema, monkeypatch, whole, pair, expected
):
    now = 0.0
    read = sqlite_adapter._read_result
    monkeypatch.setattr(sqlite_adapter, "monotonic", lambda: now)

    def read_then_advance(connection, query, limits):
        nonlocal now
        result = read(connection, query, limits)
        now = 2.0
        return result

    monkeypatch.setattr(sqlite_adapter, "_read_result", read_then_advance)
    result = search_fixtures(
        schema, [{"observations": [(None,)]}], COUNT_ALL, COUNT_PRESENT,
        budget=SearchBudget(timeout_seconds=whole), limits=SQLiteLimits(timeout_seconds=pair),
    )
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.fixtures_checked == 0
    assert result.evidence is None
    assert result.diagnostic is not None
    assert result.diagnostic.limit == expected


def test_native_error_aborts_search(schema, monkeypatch):
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("cannot open database")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unavailable)
    result = search_fixtures(schema, [{"observations": []}], COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.EXECUTION_ERROR
    assert result.fixtures_checked == 0
    assert result.diagnostic is not None
    assert result.diagnostic.stage == "execution"


@pytest.mark.parametrize(
    "values",
    [{"max_fixtures": -1}, {"max_fixtures": True}, {"timeout_seconds": 0},
     {"timeout_seconds": float("inf")}, {"timeout_seconds": "1"}],
)
def test_invalid_search_budget(values):
    with pytest.raises(ValueError):
        SearchBudget(**values)
