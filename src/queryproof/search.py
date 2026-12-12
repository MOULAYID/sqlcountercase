"""Bounded search over caller-supplied SQLite fixtures."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ._values import Row
from .runner import (
    ComparisonDiagnostic,
    ComparisonEvidence,
    ComparisonVerdict,
    _admit_pair,
    _compare_admitted,
)
from .schema import Schema
from .sqlite_adapter import (
    SQLiteLimitExceeded,
    SQLiteLimits,
    _check_deadline,
    _new_deadline,
    _validate_execution_inputs,
    _validate_timeout,
)

_SEARCH_TIMEOUT = "search_timeout_seconds"


@dataclass(frozen=True, slots=True)
class SearchBudget:
    """Maximum comparisons and cooperative wall time for a search or reduction."""

    max_fixtures: int = 100
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        if type(self.max_fixtures) is not int or self.max_fixtures < 0:
            raise ValueError("max_fixtures must be a nonnegative integer")
        _validate_timeout(self.timeout_seconds)


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A search verdict and the number of fully compared fixtures."""

    verdict: ComparisonVerdict
    fixtures_checked: int
    evidence: ComparisonEvidence | None = None
    diagnostic: ComparisonDiagnostic | None = None


def search_fixtures(
    schema: Schema,
    fixtures: Iterable[Mapping[str, list[Row] | tuple[Row, ...]]],
    left_sql: str,
    right_sql: str,
    *,
    budget: SearchBudget = SearchBudget(),
    limits: SQLiteLimits = SQLiteLimits(),
) -> SearchResult:
    """Search fixtures in order, stopping at a witness, exhaustion, or failure."""
    if type(budget) is not SearchBudget:
        raise ValueError("budget must be a SearchBudget declaration")
    deadline = _new_deadline(budget.timeout_seconds)
    try:
        _validate_execution_inputs(schema, limits)
    except SQLiteLimitExceeded as error:
        return SearchResult(
            ComparisonVerdict.INCONCLUSIVE, 0,
            diagnostic=ComparisonDiagnostic("preflight", str(error), limit=error.limit),
        )
    queries = _admit_pair(schema, left_sql, right_sql)
    if isinstance(queries, ComparisonDiagnostic):
        return SearchResult(ComparisonVerdict.UNSUPPORTED, 0, diagnostic=queries)

    checked = 0
    try:
        _check_deadline(deadline, _SEARCH_TIMEOUT)
        try:
            candidates = iter(fixtures)
        except Exception as error:
            _check_deadline(deadline, _SEARCH_TIMEOUT)
            return _source_failure(checked, error)

        while True:
            _check_deadline(deadline, _SEARCH_TIMEOUT)
            try:
                fixture = next(candidates)
            except StopIteration:
                _check_deadline(deadline, _SEARCH_TIMEOUT)
                return SearchResult(ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND, checked)
            except Exception as error:
                _check_deadline(deadline, _SEARCH_TIMEOUT)
                return _source_failure(checked, error)
            _check_deadline(deadline, _SEARCH_TIMEOUT)
            if checked == budget.max_fixtures:
                raise SQLiteLimitExceeded("max_fixtures")

            pair_deadline = _new_deadline(limits.timeout_seconds)
            result = _compare_admitted(schema, fixture, queries, limits, min(deadline, pair_deadline))
            if result.verdict is ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND:
                checked += 1
                continue
            if result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND:
                return SearchResult(result.verdict, checked + 1, evidence=result.evidence)
            diagnostic = result.diagnostic
            if (
                diagnostic is not None
                and diagnostic.limit == "timeout_seconds"
                and deadline <= pair_deadline
            ):
                raise SQLiteLimitExceeded(_SEARCH_TIMEOUT)
            _check_deadline(deadline, _SEARCH_TIMEOUT)
            return SearchResult(result.verdict, checked, diagnostic=diagnostic)
    except SQLiteLimitExceeded as error:
        return SearchResult(
            ComparisonVerdict.INCONCLUSIVE, checked,
            diagnostic=ComparisonDiagnostic("search", str(error), limit=error.limit),
        )


def _source_failure(checked: int, error: Exception) -> SearchResult:
    return SearchResult(
        ComparisonVerdict.EXECUTION_ERROR, checked,
        diagnostic=ComparisonDiagnostic("search", f"fixture source raised {type(error).__name__}"),
    )
