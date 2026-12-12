"""Compare two SQLite SELECTs over one validated fixture."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

from ._values import Row
from .results import same_bag
from .schema import Schema
from .select import BoundSelect, UnsupportedSelect, admit_select
from .sqlite_adapter import (
    SQLiteExecutionError,
    SQLiteLimitExceeded,
    SQLiteLimits,
    SQLiteResult,
    _check_deadline,
    _execute_admitted,
    _start_execution,
    _validated_snapshot,
)


class ComparisonVerdict(StrEnum):
    """Outcomes for fixture comparison and bounded search."""

    COUNTEREXAMPLE_FOUND = "COUNTEREXAMPLE_FOUND"
    NO_COUNTEREXAMPLE_FOUND = "NO_COUNTEREXAMPLE_FOUND"
    UNSUPPORTED = "UNSUPPORTED"
    INVALID_FIXTURE = "INVALID_FIXTURE"
    INCONCLUSIVE = "INCONCLUSIVE"
    EXECUTION_ERROR = "EXECUTION_ERROR"


@dataclass(frozen=True, slots=True)
class ComparisonDiagnostic:
    """Details of a comparison that could not complete."""

    stage: Literal["preflight", "admission", "fixture", "execution", "search", "minimization"]
    message: str
    side: Literal["left", "right"] | None = None
    limit: str | None = None


@dataclass(frozen=True, slots=True)
class ComparisonEvidence:
    """SQLite observations and their associated comparison inputs."""

    schema: Schema
    fixture: Mapping[str, tuple[Row, ...]]
    left_sql: str
    right_sql: str
    left: SQLiteResult
    right: SQLiteResult


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    """A verdict with complete evidence or a failure diagnostic."""

    verdict: ComparisonVerdict
    evidence: ComparisonEvidence | None = None
    diagnostic: ComparisonDiagnostic | None = None


def compare_selects(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    left_sql: str,
    right_sql: str,
    *,
    limits: SQLiteLimits = SQLiteLimits(),
) -> ComparisonResult:
    """Run both queries on the same read-only SQLite fixture and compare bags."""
    try:
        deadline = _start_execution(schema, limits)
    except SQLiteLimitExceeded as error:
        return ComparisonResult(
            ComparisonVerdict.INCONCLUSIVE,
            diagnostic=ComparisonDiagnostic("preflight", str(error), limit=error.limit),
        )
    queries = _admit_pair(schema, left_sql, right_sql)
    if isinstance(queries, ComparisonDiagnostic):
        return ComparisonResult(ComparisonVerdict.UNSUPPORTED, diagnostic=queries)
    return _compare_admitted(schema, fixture, queries, limits, deadline)


def _admit_pair(
    schema: Schema, left_sql: str, right_sql: str
) -> tuple[BoundSelect, BoundSelect] | ComparisonDiagnostic:
    side: Literal["left", "right"] = "left"
    try:
        left_query = admit_select(left_sql, schema)
        side = "right"
        right_query = admit_select(right_sql, schema)
    except UnsupportedSelect as error:
        return ComparisonDiagnostic("admission", str(error), side=side)
    return left_query, right_query


def _compare_admitted(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    queries: tuple[BoundSelect, BoundSelect],
    limits: SQLiteLimits,
    deadline: float,
) -> ComparisonResult:
    stage: Literal["fixture", "execution"] = "fixture"
    try:
        snapshot = _validated_snapshot(schema, fixture, limits)
        stage = "execution"
        left, right = _execute_admitted(schema, snapshot, queries, limits, deadline)
        matches = same_bag(left.rows, right.rows, left_arity=left.arity, right_arity=right.arity)
        _check_deadline(deadline)
    except SQLiteLimitExceeded as error:
        return ComparisonResult(
            ComparisonVerdict.INCONCLUSIVE,
            diagnostic=ComparisonDiagnostic(stage, str(error), limit=error.limit),
        )
    except SQLiteExecutionError as error:
        return ComparisonResult(
            ComparisonVerdict.EXECUTION_ERROR,
            diagnostic=ComparisonDiagnostic("execution", str(error)),
        )
    except ValueError as error:
        if stage != "fixture":
            raise
        return ComparisonResult(
            ComparisonVerdict.INVALID_FIXTURE,
            diagnostic=ComparisonDiagnostic("fixture", str(error)),
        )

    verdict = (
        ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND
        if matches
        else ComparisonVerdict.COUNTEREXAMPLE_FOUND
    )
    evidence = ComparisonEvidence(
        schema, MappingProxyType(snapshot), queries[0].sql, queries[1].sql, left, right
    )
    return ComparisonResult(verdict, evidence=evidence)
