"""Shared result serialization for CLI and HTTP entry points."""

import json
from dataclasses import asdict

from .generation import generate_fixtures
from .replay import ReplayVerdict, replay_witness
from .runner import ComparisonVerdict
from .schema import Schema
from .search import SearchBudget, search_fixtures
from .sqlite_adapter import SQLiteLimits
from .witness import dumps_witness


def compare_report(schema: Schema, left: str, right: str, *, budget: SearchBudget,
                   max_rows_per_table: int, integer_domain: tuple[int, ...],
                   limits: SQLiteLimits = SQLiteLimits()) -> tuple[dict, int]:
    fixtures = generate_fixtures(
        schema, max_rows_per_table=max_rows_per_table, integer_domain=integer_domain,
    )
    result = search_fixtures(schema, fixtures, left, right, budget=budget, limits=limits)
    report = {"verdict": result.verdict, "fixtures_checked": result.fixtures_checked}
    if result.diagnostic is not None:
        report["diagnostic"] = asdict(result.diagnostic)
    if result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND:
        assert result.evidence is not None
        report["witness"] = json.loads(dumps_witness(result.evidence))
        return report, 1
    return report, {
        ComparisonVerdict.NO_COUNTEREXAMPLE_FOUND: 0,
        ComparisonVerdict.INCONCLUSIVE: 3,
    }.get(result.verdict, 2)


def replay_report(document: str | bytes, *, limits: SQLiteLimits = SQLiteLimits()) -> tuple[dict, int]:
    result = replay_witness(document, limits=limits)
    report = {
        "verdict": result.verdict,
        "message": result.message,
        "side": result.side,
        "mismatched_sides": result.mismatched_sides,
        "limit": result.limit,
    }
    return report, {
        ReplayVerdict.CONFIRMED: 0,
        ReplayVerdict.OBSERVATION_MISMATCH: 1,
        ReplayVerdict.INCONCLUSIVE: 3,
    }.get(result.verdict, 2)
