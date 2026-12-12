"""Notebook displays for bounded comparison and version 1 witness replay."""

import json
from dataclasses import dataclass
from pathlib import Path

from ._reports import compare_report, replay_report
from .schema import Schema
from .search import SearchBudget
from .sqlite_adapter import SQLiteLimits
from .witness import _DEFAULT_MAX_BYTES, loads_witness


@dataclass(frozen=True, slots=True)
class NotebookReport:
    """A QueryProof report with a structured Jupyter display."""

    data: dict

    @property
    def verdict(self) -> str:
        return self.data["verdict"]

    @property
    def witness(self) -> dict | None:
        return self.data.get("witness")

    def save_witness(self, path: str | Path) -> Path:
        """Write a version 1 witness to a new file and return its path."""
        witness = self.witness
        if witness is None:
            raise ValueError("This report has no counterexample witness")
        destination = Path(path)
        document = json.dumps(witness, separators=(",", ":"))
        loads_witness(document)
        with destination.open("x", encoding="utf-8") as stream:
            stream.write(document)
        return destination

    def _repr_mimebundle_(self, include=None, exclude=None):
        summary = {key: value for key, value in self.data.items() if key != "witness"}
        if self.witness is not None:
            summary["witness"] = "Version 1 witness available via .witness or .save_witness()"
        bundle = {"text/plain": json.dumps(summary, indent=2), "application/json": self.data}
        return {
            mime: content for mime, content in bundle.items()
            if (include is None or mime in include) and (exclude is None or mime not in exclude)
        }


def compare_sql(
    schema: Schema,
    left: str,
    right: str,
    *,
    budget: SearchBudget = SearchBudget(),
    limits: SQLiteLimits = SQLiteLimits(),
    max_rows_per_table: int = 2,
    integer_domain: tuple[int, ...] = (-1, 0, 1),
) -> NotebookReport:
    """Search generated fixtures and display the verdict and any witness."""
    if type(limits) is not SQLiteLimits:
        raise ValueError("limits must be a SQLiteLimits declaration")
    if type(max_rows_per_table) is not int or not 0 <= max_rows_per_table <= limits.max_fixture_rows:
        raise ValueError("max_rows_per_table must be between zero and the fixture row limit")
    report, _ = compare_report(
        schema, left, right, budget=budget, limits=limits, max_rows_per_table=max_rows_per_table,
        integer_domain=integer_domain,
    )
    return NotebookReport(report)


def replay(document: str | bytes | Path, *, limits: SQLiteLimits = SQLiteLimits()) -> NotebookReport:
    """Replay witness JSON or a witness file given as a Path."""
    if isinstance(document, Path):
        with document.open("rb") as stream:
            document = stream.read(_DEFAULT_MAX_BYTES + 1)
    report, _ = replay_report(document, limits=limits)
    return NotebookReport(report)
