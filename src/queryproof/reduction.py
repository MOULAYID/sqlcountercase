"""Constraint-aware row deletion for a SQLite counterexample."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from ._values import Fixture, Row
from .runner import (
    ComparisonDiagnostic,
    ComparisonEvidence,
    ComparisonResult,
    ComparisonVerdict,
    _admit_pair,
    _compare_admitted,
)
from .schema import Schema
from .search import SearchBudget
from .sqlite_adapter import (
    SQLiteLimitExceeded,
    SQLiteLimits,
    _check_deadline,
    _new_deadline,
    _validate_execution_inputs,
)

_RowId = tuple[str, int]
_TIMEOUT = "minimization_timeout_seconds"


@dataclass(frozen=True, slots=True)
class MinimizationResult:
    """Outcome and most recent confirmed witness, if any."""

    verdict: ComparisonVerdict
    trials: int
    evidence: ComparisonEvidence | None = None
    diagnostic: ComparisonDiagnostic | None = None

    @property
    def locally_minimal(self) -> bool:
        """Whether every single-row deletion with its dependencies was checked."""
        return self.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND


def minimize_fixture(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    left_sql: str,
    right_sql: str,
    *,
    budget: SearchBudget = SearchBudget(),
    limits: SQLiteLimits = SQLiteLimits(),
) -> MinimizationResult:
    """Confirm and shrink a fixture while preserving constraints and divergence."""
    if type(budget) is not SearchBudget:
        raise ValueError("budget must be a SearchBudget declaration")
    deadline = _new_deadline(budget.timeout_seconds)
    trials = 0
    best: ComparisonEvidence | None = None
    try:
        _validate_execution_inputs(schema, limits)
        queries = _admit_pair(schema, left_sql, right_sql)
        if isinstance(queries, ComparisonDiagnostic):
            return MinimizationResult(ComparisonVerdict.UNSUPPORTED, trials, diagnostic=queries)

        def compare(candidate: Mapping[str, list[Row] | tuple[Row, ...]]) -> ComparisonResult:
            nonlocal trials
            _check_deadline(deadline, _TIMEOUT)
            if trials == budget.max_fixtures:
                raise SQLiteLimitExceeded("max_fixtures")
            trials += 1
            pair_deadline = _new_deadline(limits.timeout_seconds)
            result = _compare_admitted(
                schema, candidate, queries, limits, min(deadline, pair_deadline)
            )
            if (
                result.diagnostic is not None
                and result.diagnostic.limit == "timeout_seconds"
                and deadline <= pair_deadline
            ):
                raise SQLiteLimitExceeded(_TIMEOUT)
            return result

        original = compare(fixture)
        if original.verdict is not ComparisonVerdict.COUNTEREXAMPLE_FOUND:
            return MinimizationResult(original.verdict, trials, diagnostic=original.diagnostic)
        best = original.evidence
        assert best is not None

        while True:
            for candidate in _deletions(schema, best.fixture):
                result = compare(candidate)
                if result.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND:
                    continue
                if result.verdict is not ComparisonVerdict.COUNTEREXAMPLE_FOUND:
                    return MinimizationResult(result.verdict, trials, best, result.diagnostic)
                best = result.evidence
                assert best is not None
                break
            else:
                _check_deadline(deadline, _TIMEOUT)
                return MinimizationResult(ComparisonVerdict.COUNTEREXAMPLE_FOUND, trials, best)
    except SQLiteLimitExceeded as error:
        return MinimizationResult(
            ComparisonVerdict.INCONCLUSIVE, trials, best,
            ComparisonDiagnostic("minimization", str(error), limit=error.limit),
        )


def _deletions(schema: Schema, fixture: Mapping[str, tuple[Row, ...]]) -> Iterator[Fixture]:
    rows = [
        (table.name, index)
        for table in schema.tables
        for index in range(len(fixture[table.name]))
    ]
    if not rows:
        return
    yield {table.name: () for table in schema.tables}
    if len(rows) == 1:
        return

    dependents = _index_dependents(schema, fixture)
    size = (len(rows) + 1) // 2
    while True:
        for start in range(0, len(rows) - size + 1, size):
            pending = rows[start:start + size]
            deleted = set(pending)
            while pending:
                for child in dependents.get(pending.pop(), ()):
                    if child not in deleted:
                        deleted.add(child)
                        pending.append(child)
            if len(deleted) < len(rows):
                yield {
                    name: tuple(row for index, row in enumerate(bag) if (name, index) not in deleted)
                    for name, bag in fixture.items()
                }
        if size == 1:
            return
        size = (size + 1) // 2


def _index_dependents(
    schema: Schema, fixture: Mapping[str, tuple[Row, ...]]
) -> dict[_RowId, list[_RowId]]:
    positions = {
        table.name: {column.name.lower(): index for index, column in enumerate(table.columns)}
        for table in schema.tables
    }
    keys: dict[tuple[str, int], _RowId] = {}
    for table in schema.tables:
        if table.primary_key is None:
            continue
        column = positions[table.name][table.primary_key.lower()]
        for index, row in enumerate(fixture[table.name]):
            key = row[column]
            assert key is not None  # The incumbent is a validated fixture.
            keys[table.name.lower(), key] = (table.name, index)

    dependents: dict[_RowId, list[_RowId]] = {}
    for table in schema.tables:
        for foreign_key in table.foreign_keys:
            column = positions[table.name][foreign_key.column.lower()]
            parent = foreign_key.references_table.lower()
            for index, row in enumerate(fixture[table.name]):
                key = row[column]
                if key is not None:
                    parent_row = keys[parent, key]
                    dependents.setdefault(parent_row, []).append((table.name, index))
    return dependents
