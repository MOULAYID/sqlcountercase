"""Replay a recorded version 1 witness in the disposable SQLite adapter."""

import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from .results import same_bag
from .runner import ComparisonEvidence, ComparisonVerdict, _admit_pair, _compare_admitted
from .sqlite_adapter import (
    SQLiteLimitExceeded,
    SQLiteLimits,
    SQLiteResult,
    _check_deadline,
    _start_execution,
)
from .witness import (
    UnsupportedWitnessVersion,
    Witness,
    WitnessError,
    WitnessSizeExceeded,
    _DEFAULT_MAX_BYTES,
    _validate_max_bytes,
    loads_witness,
)


class ReplayVerdict(StrEnum):
    """Outcomes for attempting to reproduce recorded observations."""

    CONFIRMED = "CONFIRMED"
    INVALID_WITNESS = "INVALID_WITNESS"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNSUPPORTED_QUERY = "UNSUPPORTED_QUERY"
    ENGINE_MISMATCH = "ENGINE_MISMATCH"
    OBSERVATION_MISMATCH = "OBSERVATION_MISMATCH"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Replay verdict with actual observations when both queries completed."""

    verdict: ReplayVerdict
    actual: ComparisonEvidence | None = None
    message: str | None = None
    side: Literal["left", "right"] | None = None
    mismatched_sides: tuple[Literal["left", "right"], ...] = ()
    limit: str | None = None


def replay_witness(
    document: Witness | str | bytes,
    *,
    limits: SQLiteLimits = SQLiteLimits(),
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> ReplayResult:
    """Confirm both recorded observations on the exact SQLite version."""
    _validate_max_bytes(max_bytes)
    if type(limits) is not SQLiteLimits:
        raise ValueError("limits must be a SQLiteLimits declaration")
    try:
        witness = document if type(document) is Witness else loads_witness(document, max_bytes=max_bytes)
    except WitnessSizeExceeded as error:
        return ReplayResult(ReplayVerdict.INCONCLUSIVE, message=str(error), limit="max_bytes")
    except UnsupportedWitnessVersion as error:
        return ReplayResult(ReplayVerdict.UNSUPPORTED_VERSION, message=str(error))
    except WitnessError as error:
        return ReplayResult(ReplayVerdict.INVALID_WITNESS, message=str(error))

    expected = witness.expected
    try:
        deadline = _start_execution(expected.schema, limits)
    except SQLiteLimitExceeded as error:
        return ReplayResult(ReplayVerdict.INCONCLUSIVE, message=str(error), limit=error.limit)
    queries = _admit_pair(expected.schema, expected.left_sql, expected.right_sql)
    if not isinstance(queries, tuple):
        return ReplayResult(ReplayVerdict.UNSUPPORTED_QUERY, message=queries.message, side=queries.side)
    if sqlite3.sqlite_version != expected.left.engine_version:
        return ReplayResult(
            ReplayVerdict.ENGINE_MISMATCH,
            message=f"witness requires SQLite {expected.left.engine_version}; "
                    f"runtime uses SQLite {sqlite3.sqlite_version}",
        )

    comparison = _compare_admitted(expected.schema, expected.fixture, queries, limits, deadline)
    actual = comparison.evidence
    if actual is None:
        diagnostic = comparison.diagnostic
        assert diagnostic is not None
        verdict = {
            ComparisonVerdict.INVALID_FIXTURE: ReplayVerdict.INVALID_WITNESS,
            ComparisonVerdict.INCONCLUSIVE: ReplayVerdict.INCONCLUSIVE,
            ComparisonVerdict.EXECUTION_ERROR: ReplayVerdict.EXECUTION_ERROR,
        }[comparison.verdict]
        return ReplayResult(verdict, message=diagnostic.message, limit=diagnostic.limit)

    mismatches: list[Literal["left", "right"]] = []
    if not _matches(expected.left, actual.left):
        mismatches.append("left")
    if not _matches(expected.right, actual.right):
        mismatches.append("right")
    try:
        _check_deadline(deadline)
    except SQLiteLimitExceeded as error:
        return ReplayResult(ReplayVerdict.INCONCLUSIVE, message=str(error), limit=error.limit)
    if mismatches:
        return ReplayResult(
            ReplayVerdict.OBSERVATION_MISMATCH, actual=actual, mismatched_sides=tuple(mismatches)
        )
    return ReplayResult(ReplayVerdict.CONFIRMED, actual=actual)


def _matches(expected: SQLiteResult, actual: SQLiteResult) -> bool:
    return same_bag(
        expected.rows, actual.rows, left_arity=expected.arity, right_arity=actual.arity
    )
