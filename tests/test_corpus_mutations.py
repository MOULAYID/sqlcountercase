import json

import pytest

from benchmarks.corpus import run_mutations as mutations
from benchmarks.corpus.run_oracles import build_report as build_oracle_report, report_passed


def load_corpus():
    return json.loads(mutations.CORPUS_PATH.read_text(encoding="utf-8"))


def test_mutations_are_stable_single_edits_of_equivalent_seeds():
    corpus = load_corpus()
    seeds = {case["id"]: case for case in corpus["cases"] if case["label"] == "equivalent"}
    generated = list(mutations.generate_mutations(corpus))
    assert generated == list(mutations.generate_mutations(corpus))
    assert len({mutation["id"] for mutation in generated}) == len(generated) == 15
    assert {mutation["seed"] for mutation in generated} == seeds.keys()
    for mutation, (seed, _, original, replacement) in zip(generated, mutations.EDITS, strict=True):
        source = seeds[seed]["queries"]["left"]["sql"]
        before, after = source.split(original)
        assert mutation["queries"]["left"]["sql"] == source
        assert mutation["queries"]["right"]["sql"] == before + replacement + after


def test_mutator_rejects_a_seed_with_a_missing_edit_anchor():
    corpus = load_corpus()
    case = next(case for case in corpus["cases"] if case["id"] == "count-nonnull-filter")
    case["queries"]["left"]["sql"] = "SELECT COUNT(*) FROM items"
    with pytest.raises(ValueError, match="count-star requires exactly one changing edit"):
        list(mutations.generate_mutations(corpus))


def test_summary_keeps_equivalent_and_unclassified_mutants_out_of_detection_rate():
    records = [
        {"id": "control", "classification": "equivalent_control", "authored": {}, "augmented": {}},
        {"id": "unknown", "classification": "unclassified_survivor", "authored": {}, "augmented": {}},
    ]
    summary = mutations.summarize(records)
    assert summary["authored"] == {
        "detected": 0, "confirmed_inequivalent": 0, "detection_rate": None, "survivors": [],
    }
    assert summary["equivalent_controls"] == ["control"]
    assert summary["unclassified_survivors"] == ["unknown"]


def test_recorded_mutation_benchmark_reproduces_coverage_and_survivors():
    report_path = mutations.CORPUS_PATH.with_name("mutation-v1-results.json")
    recorded = json.loads(report_path.read_text(encoding="utf-8"))
    reproduced = mutations.build_report(load_corpus())
    assert recorded.pop("sqlite_version")
    assert reproduced.pop("sqlite_version")
    assert reproduced == recorded
    assert reproduced["summary"]["authored"]["detected"] == 11
    assert reproduced["summary"]["augmented"]["detected"] == 12
    assert reproduced["summary"]["augmented"]["confirmed_inequivalent"] == 13
    assert reproduced["summary"]["unclassified_survivors"] == []

    by_operator = {record["operator"]: record for record in reproduced["mutations"]}
    guard = by_operator["guard-negative-marker"]
    assert guard["authored"]["verdict"] == "NO_COUNTEREXAMPLE_FOUND"
    assert guard["augmented"]["witness_fixture"] == {"items": [["1", "-1"]]}
    survivor = by_operator["exclude-seven"]
    assert survivor["augmented"]["verdict"] == "NO_COUNTEREXAMPLE_FOUND"
    assert survivor["audit_witness_fixture"] == {"items": [["7", None]]}
    for operator in mutations.EQUIVALENT_CONTROLS:
        assert by_operator[operator]["classification"] == "equivalent_control"
        assert by_operator[operator]["augmented"]["verdict"] == "NO_COUNTEREXAMPLE_FOUND"


def test_version_two_adds_one_case_with_independent_engine_agreement():
    v1 = load_corpus()
    v2_path = mutations.CORPUS_PATH.with_name("cases-v2.json")
    v2 = json.loads(v2_path.read_text(encoding="utf-8"))
    assert v2["version"] == "2"
    assert {**v2, "version": "1", "cases": v2["cases"][:-1]} == v1
    new_case = v2["cases"][-1]
    assert new_case["id"] == "positive-value-excludes-seven"
    assert new_case["id"] not in {case["id"] for case in v1["cases"]}
    assert new_case["label"] == "inequivalent"
    assert report_passed(build_oracle_report(v2))


def test_version_two_mutation_benchmark_catches_exclude_seven_in_authored_pool():
    corpus = json.loads(mutations.CORPUS_PATH.with_name("cases-v2.json").read_text(encoding="utf-8"))
    recorded_path = mutations.CORPUS_PATH.with_name("mutation-v2-results.json")
    recorded = json.loads(recorded_path.read_text(encoding="utf-8"))
    reproduced = mutations.build_report(corpus)
    assert recorded.pop("sqlite_version")
    assert reproduced.pop("sqlite_version")
    assert reproduced == recorded

    baseline_path = mutations.CORPUS_PATH.with_name("mutation-v1-results.json")
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert reproduced["generation"] == baseline["generation"]
    assert [r["queries"] for r in reproduced["mutations"]] == [r["queries"] for r in baseline["mutations"]]
    for tier, detected in (("authored", 12), ("augmented", 13)):
        assert reproduced["summary"][tier]["detected"] == detected
        assert reproduced["summary"][tier]["confirmed_inequivalent"] == 13
    assert reproduced["summary"]["augmented"]["survivors"] == []
    assert reproduced["summary"]["unclassified_survivors"] == []

    record = next(r for r in reproduced["mutations"] if r["operator"] == "exclude-seven")
    for tier in ("authored", "augmented"):
        assert record[tier]["witness_fixture"] == corpus["cases"][-1]["fixture"]
    assert "audit_witness_fixture" not in record
