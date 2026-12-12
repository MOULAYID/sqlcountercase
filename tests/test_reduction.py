import sqlite3

import pytest

from queryproof import (
    Column,
    ComparisonVerdict,
    ForeignKey,
    Schema,
    SearchBudget,
    Table,
    compare_selects,
    minimize_fixture,
    validate_fixture,
)
from queryproof import reduction, sqlite_adapter

COUNT_ALL = "SELECT COUNT(*) FROM observations"
COUNT_PRESENT = "SELECT COUNT(value) FROM observations"


@pytest.fixture
def schema():
    return Schema((Table("observations", (Column("value", nullable=True),)),))


def test_removes_noise_and_reproduces_difference_without_editing_input(schema):
    rows = [(2,), (1,), (None,), (3,)]
    fixture = {"observations": rows}
    result = minimize_fixture(schema, fixture, COUNT_ALL, COUNT_PRESENT)
    repeat = minimize_fixture(schema, fixture, COUNT_ALL, COUNT_PRESENT)
    assert result == repeat
    assert result.locally_minimal
    assert result.evidence is not None
    assert result.evidence.fixture == {"observations": ((None,),)}
    assert (result.evidence.left.rows, result.evidence.right.rows) == (((1,),), ((0,),))
    replay = compare_selects(schema, result.evidence.fixture, COUNT_ALL, COUNT_PRESENT)
    assert replay.evidence == result.evidence
    assert rows == [(2,), (1,), (None,), (3,)]


def test_identical_keyless_rows_are_individual_deletion_targets(schema):
    result = minimize_fixture(
        schema, {"observations": [(None,)] * 4},
        "SELECT value FROM observations", "SELECT DISTINCT value FROM observations",
    )
    assert result.locally_minimal
    assert result.evidence is not None
    assert result.evidence.fixture == {"observations": ((None,), (None,))}


def test_empty_fixture_can_be_a_minimum_for_arity_divergence(schema):
    result = minimize_fixture(
        schema, {"observations": [(1,), (None,)]},
        "SELECT value FROM observations", "SELECT value, NULL FROM observations",
        budget=SearchBudget(max_fixtures=2),
    )
    assert result.locally_minimal
    assert result.trials == 2
    assert result.evidence is not None
    assert result.evidence.fixture == {"observations": ()}
    assert (result.evidence.left.arity, result.evidence.right.arity) == (1, 2)


@pytest.fixture
def keyed_schema():
    parent = Table("Parent", (Column("Id", nullable=False),), primary_key="ID")
    child = Table(
        "Child", (Column("Id", nullable=False), Column("Parent_Id", nullable=True)),
        primary_key="id", foreign_keys=(ForeignKey("parent_id", "PARENT"),),
    )
    leaf = Table(
        "Leaf", (Column("Id", nullable=False),),
        primary_key="id", foreign_keys=(ForeignKey("id", "CHILD"),),
    )
    return Schema((leaf, child, parent))


def test_deleting_a_parent_propagates_through_transitive_and_shared_keys(keyed_schema):
    fixture = {"Leaf": ((10,), (11,)), "Child": ((10, 0), (11, 1)), "Parent": ((0,), (1,))}
    for candidate in reduction._deletions(keyed_schema, fixture):
        validate_fixture(keyed_schema, candidate)
        if candidate == {"Leaf": ((10,),), "Child": ((10, 0),), "Parent": ((0,),)}:
            break
    else:
        pytest.fail("the parent-only deletion must also remove its child and grandchild")


def test_minimum_join_witness_retains_required_ancestor_chain(keyed_schema, monkeypatch):
    fixture = {"Leaf": [(10,), (11,)], "Child": [(10, 0), (11, 1)], "Parent": [(0,), (1,), (2,)]}
    original_compare = reduction._compare_admitted

    def checked_compare(schema, trial, *args):
        validate_fixture(schema, trial)
        return original_compare(schema, trial, *args)

    monkeypatch.setattr(reduction, "_compare_admitted", checked_compare)
    result = minimize_fixture(
        keyed_schema, fixture,
        "SELECT p.id FROM Parent AS p JOIN Child AS c ON p.id = c.parent_id "
        "JOIN Leaf AS l ON c.id = l.id",
        "SELECT p.id FROM Parent AS p JOIN Child AS c ON p.id = c.parent_id "
        "JOIN Leaf AS l ON c.id = l.id WHERE p.id > 10",
    )
    assert result.locally_minimal
    assert result.evidence is not None
    assert [len(rows) for rows in result.evidence.fixture.values()] == [1, 1, 1]
    validate_fixture(keyed_schema, result.evidence.fixture)


def test_null_foreign_key_survives_removal_of_the_last_parent(keyed_schema):
    result = minimize_fixture(
        keyed_schema, {"Leaf": [], "Child": [(10, None)], "Parent": [(1,)]},
        "SELECT COUNT(*) FROM Child", "SELECT COUNT(parent_id) FROM Child",
    )
    assert result.locally_minimal
    assert result.evidence is not None
    assert result.evidence.fixture == {"Leaf": (), "Child": ((10, None),), "Parent": ()}


@pytest.mark.parametrize(("budget", "trials", "row_count"), [(0, 0, None), (1, 1, 4), (3, 3, 2)])
def test_budget_cutoff_returns_best_confirmed_witness(schema, budget, trials, row_count):
    result = minimize_fixture(
        schema, {"observations": [(1,), (1,), (1,), (None,)]}, COUNT_ALL, COUNT_PRESENT,
        budget=SearchBudget(max_fixtures=budget),
    )
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert not result.locally_minimal
    assert result.trials == trials
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "max_fixtures"
    if row_count is None:
        assert result.evidence is None
    else:
        assert result.evidence is not None
        assert len(result.evidence.fixture["observations"]) == row_count
        assert result.evidence.left.rows != result.evidence.right.rows


def test_matching_baseline_does_not_start_reduction(schema):
    result = minimize_fixture(schema, {"observations": [(1,)]}, COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
    assert result.trials == 1
    assert result.evidence is None


def test_invalid_fixture_and_unsupported_sql_retain_structured_errors(schema):
    invalid = minimize_fixture(schema, {"observations": [(True,)]}, COUNT_ALL, COUNT_PRESENT)
    unsupported = minimize_fixture(schema, {"observations": []}, COUNT_ALL, "SELECT 1")
    assert invalid.verdict is ComparisonVerdict.INVALID_FIXTURE
    assert invalid.trials == 1
    assert unsupported.verdict is ComparisonVerdict.UNSUPPORTED
    assert unsupported.trials == 0
    assert unsupported.diagnostic is not None
    assert unsupported.diagnostic.side == "right"


def test_deadline_after_baseline_keeps_confirmed_evidence(schema, monkeypatch):
    now = 0.0
    compare = reduction._compare_admitted
    monkeypatch.setattr(sqlite_adapter, "monotonic", lambda: now)

    def compare_and_advance(*args):
        nonlocal now
        result = compare(*args)
        now = 2.0
        return result

    monkeypatch.setattr(reduction, "_compare_admitted", compare_and_advance)
    result = minimize_fixture(
        schema, {"observations": [(None,), (1,)]}, COUNT_ALL, COUNT_PRESENT,
        budget=SearchBudget(timeout_seconds=1),
    )
    assert result.verdict is ComparisonVerdict.INCONCLUSIVE
    assert result.trials == 1
    assert result.evidence is not None
    assert result.diagnostic is not None
    assert result.diagnostic.limit == "minimization_timeout_seconds"


def test_candidate_execution_failure_does_not_replace_confirmed_evidence(schema, monkeypatch):
    read = sqlite_adapter._read_result
    reads = 0

    def fail_candidate(*args):
        nonlocal reads
        reads += 1
        if reads > 2:
            raise sqlite3.OperationalError("simulated failure")
        return read(*args)

    monkeypatch.setattr(sqlite_adapter, "_read_result", fail_candidate)
    result = minimize_fixture(schema, {"observations": [(None,)]}, COUNT_ALL, COUNT_PRESENT)
    assert result.verdict is ComparisonVerdict.EXECUTION_ERROR
    assert not result.locally_minimal
    assert result.trials == 2
    assert result.evidence is not None
    assert result.evidence.fixture == {"observations": ((None,),)}
