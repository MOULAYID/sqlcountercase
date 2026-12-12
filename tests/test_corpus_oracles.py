"""Verify the benchmark corpus with independent native engine results."""

import json
import runpy
from collections import Counter
from copy import deepcopy
from pathlib import Path

import pytest

CORPUS_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "corpus"
CORPUS = json.loads((CORPUS_DIR / "cases-v1.json").read_text(encoding="utf-8"))
ENGINES = ("sqlite", "duckdb")


@pytest.fixture(scope="module")
def oracle_runner():
    return runpy.run_path(str(CORPUS_DIR / "run_oracles.py"))


@pytest.fixture(scope="module")
def report(oracle_runner):
    return oracle_runner["build_report"](CORPUS)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_native_engine_matches_hand_observations(engine, case, report):
    record = report["cases"][case["id"]][engine]
    assert "error" not in record, record
    assert record["observed_label"] == case["label"]
    assert record["matches_hand_label"] is True
    assert record["matches_expected"] is True
    for side in ("left", "right"):
        expected = case["queries"][side]["expected"]
        actual = record["observations"][side]
        assert actual["arity"] == expected["arity"]
        assert Counter(map(tuple, actual["rows"])) == Counter(map(tuple, expected["rows"]))


def test_checked_in_report_matches_live_bags_and_corpus_revision(report, oracle_runner):
    recorded = json.loads((CORPUS_DIR / "oracle-v1-results.json").read_text(encoding="utf-8"))
    assert recorded["corpus_sha256"] == report["corpus_sha256"]
    assert recorded["corpus_version"] == CORPUS["version"]
    assert recorded["cases"].keys() == report["cases"].keys()
    assert oracle_runner["report_passed"](recorded)
    assert oracle_runner["report_passed"](report)
    for case_id, case in report["cases"].items():
        for engine in ENGINES:
            for side in ("left", "right"):
                current = case[engine]["observations"][side]
                saved = recorded["cases"][case_id][engine]["observations"][side]
                assert oracle_runner["observation_key"](current) == oracle_runner["observation_key"](saved)


def test_version_two_report_reproduces_version_one_observations(oracle_runner):
    v1 = json.loads((CORPUS_DIR / "oracle-v1-results.json").read_text(encoding="utf-8"))
    v2 = json.loads((CORPUS_DIR / "oracle-v2-results.json").read_text(encoding="utf-8"))
    corpus = json.loads((CORPUS_DIR / "cases-v2.json").read_text(encoding="utf-8"))
    assert v2["corpus_version"] == "2"
    assert v2["corpus_sha256"] == oracle_runner["corpus_digest"](corpus)
    assert v2["cases"].keys() == {case["id"] for case in corpus["cases"]}
    assert oracle_runner["report_passed"](v2)
    for case_id, previous in v1["cases"].items():
        for engine in ENGINES:
            for side in ("left", "right"):
                before = previous[engine]["observations"][side]
                after = v2["cases"][case_id][engine]["observations"][side]
                assert oracle_runner["observation_key"](before) == oracle_runner["observation_key"](after)


@pytest.mark.parametrize("engine", ENGINES)
def test_native_loader_handles_child_first_declarations(oracle_runner, engine):
    case = next(case for case in CORPUS["cases"] if case["id"] == "foreign-key-join-with-null-guard")
    schema = {"tables": list(reversed(CORPUS["schemas"]["keys"]["tables"]))}
    observed = oracle_runner["run_case"](engine, schema, case)
    assert observed.get("matches_expected"), observed


def test_report_distinguishes_engine_errors_and_annotation_mismatches(oracle_runner):
    corpus = deepcopy(CORPUS)
    first, second = corpus["cases"][:2]
    corpus["cases"] = [first, second]
    first["queries"]["right"]["sql"] = "SELECT missing_column FROM items"
    second["queries"]["left"]["expected"]["rows"] = []

    report = oracle_runner["build_report"](corpus)
    rejected = report["cases"][first["id"]]
    mismatched = report["cases"][second["id"]]
    assert rejected["same_observations"] is None
    assert mismatched["same_observations"] is True
    for engine in ENGINES:
        assert rejected[engine]["error"]["stage"] == "right"
        assert mismatched[engine]["matches_hand_label"] is True
        assert mismatched[engine]["matches_expected"] is False
    assert not oracle_runner["report_passed"](report)
