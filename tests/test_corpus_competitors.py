"""Verify pinned-tool evidence without requiring Docker or ParSEval in pytest."""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from benchmarks.comparison.run import PARSEVAL_REVISION, SQLEQ_REVISION
from benchmarks.corpus.run_competitors import (
    decode_sqleq_witness,
    replay_tables,
    run_parseval_case,
)
from benchmarks.corpus.run_oracles import corpus_digest

CORPUS_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "corpus"
CORPUS = json.loads((CORPUS_DIR / "cases-v1.json").read_text(encoding="utf-8"))
TOOLS = ("parseval", "sqleq")


@pytest.fixture(scope="module")
def reports():
    return {
        tool: json.loads((CORPUS_DIR / f"{tool}-v1-results.json").read_text(encoding="utf-8"))
        for tool in TOOLS
    }


def test_recorded_runs_cover_the_same_pinned_corpus(reports):
    revisions = {"parseval": PARSEVAL_REVISION, "sqleq": SQLEQ_REVISION}
    for tool, report in reports.items():
        assert report["tool"] == tool
        assert report["environment"]["source_revision"] == revisions[tool]
        assert report["corpus_sha256"] == corpus_digest(CORPUS)
        assert report["cases"].keys() == {case["id"] for case in CORPUS["cases"]}
    assert reports["parseval"]["environment"]["search"] == {
        "engine": "sqlite", "configuration": "tool defaults",
    }
    assert reports["sqleq"]["environment"]["search"] == {
        "engine": "postgres", "seed": 0, "trials": 120, "rows": 5, "client_timeout_seconds": 90,
    }


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_recorded_witnesses_replay_against_checked_constraints(reports, tool, case):
    record = reports[tool]["cases"][case["id"]]
    if case["label"] == "equivalent":
        assert record["verdict"] == {"parseval": "UNKNOWN", "sqleq": "NO-COUNTEREXAMPLE"}[tool]
        assert "sqlite_replay" not in record
        return
    assert record["verdict"] == {"parseval": "NEQ", "sqleq": "NOT-EQUIVALENT"}[tool]
    witness = record["sqlite_replay"]
    if tool == "sqleq":
        tables = decode_sqleq_witness(record["stdout"])
    else:
        assert witness["reported_bags_match"] is True
        tables = {
            name: [[None if cell is None else int(cell) for cell in row] for row in rows]
            for name, rows in witness["fixture"].items()
        }
    replay = replay_tables(CORPUS["schemas"][case["schema"]], case, tables)
    assert replay["fixture"] == witness["fixture"]
    assert replay["diverges"] is True and witness["diverges"] is True


@pytest.mark.parametrize("tool", TOOLS)
def test_version_two_reproduces_competitor_outcomes(reports, tool):
    corpus = json.loads((CORPUS_DIR / "cases-v2.json").read_text(encoding="utf-8"))
    report = json.loads((CORPUS_DIR / f"{tool}-v2-results.json").read_text(encoding="utf-8"))
    assert report["corpus_sha256"] == corpus_digest(corpus)
    assert report["corpus_version"] == "2"
    assert report["environment"] == reports[tool]["environment"]
    assert report["cases"].keys() == {case["id"] for case in corpus["cases"]}
    for case in corpus["cases"]:
        case_id = case["id"]
        record = report["cases"][case_id]
        if case_id in reports[tool]["cases"]:
            previous = reports[tool]["cases"][case_id]
            assert record["verdict"] == previous["verdict"]
            assert record.get("sqlite_replay") == previous.get("sqlite_replay")
        if case["label"] == "inequivalent":
            assert record["verdict"] == {"parseval": "NEQ", "sqleq": "NOT-EQUIVALENT"}[tool]
            fixture = record["sqlite_replay"]["fixture"]
            tables = {
                name: [[None if cell is None else int(cell) for cell in row] for row in rows]
                for name, rows in fixture.items()
            }
            assert replay_tables(corpus["schemas"][case["schema"]], case, tables)["diverges"]
        else:
            assert "sqlite_replay" not in record


@pytest.mark.parametrize("text", [
    "",
    "counterexample: parents=[] parents=[]",
    "counterexample: clock: ignored  |  parents=[]",
    "counterexample: parents=[('x',NULL)]",
    "counterexample: parents=[('1',NULL)] trailing data",
])
def test_sqleq_decoder_rejects_partial_or_unsupported_witness_text(text):
    with pytest.raises(ValueError):
        decode_sqleq_witness(text)


def test_sqleq_decoder_preserves_nulls_duplicate_rows_and_signed_boundaries():
    native = """NOT-EQUIVALENT
counterexample: public."lhs"=[('-9223372036854775808',NULL); ('-9223372036854775808',NULL)]  rhs=[]
engine: postgres 17.11
"""
    assert decode_sqleq_witness(native) == {
        "lhs": [[-(2**63), None], [-(2**63), None]],
        "rhs": [],
    }


def test_replay_rejects_orphan_in_competitor_fixture():
    case = next(case for case in CORPUS["cases"] if case["id"] == "foreign-key-join-without-null-guard")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        replay_tables(CORPUS["schemas"]["keys"], case, {"children": [[10, 99]]})


def test_parseval_replay_keeps_reported_bag_disagreement_visible():
    case = next(case for case in CORPUS["cases"] if case["id"] == "count-star-vs-nullable-column")

    def disprove(*args):
        return SimpleNamespace(
            verdict="NEQ",
            error=None,
            proof=SimpleNamespace(tables={"items": [[None, None]]}, results=([(0,)], [(1,)])),
        )

    record = run_parseval_case(disprove, CORPUS["schemas"]["values"], case)
    assert record["verdict"] == "NEQ"
    assert record["sqlite_replay"]["diverges"] is True
    assert record["sqlite_replay"]["reported_bags_match"] is False
