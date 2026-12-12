import json
from collections import Counter
from itertools import product

import pytest

from benchmarks.corpus import measure_resources as measurement


def load_corpus(version=1):
    return json.loads(measurement.CORPUS_PATH.with_name(f"cases-v{version}.json").read_text(encoding="utf-8"))


def test_measure_reads_cpu_delta_and_absolute_memory_peak(monkeypatch):
    files = {"cpu.stat": "usage_usec 10\nuser_usec 7\n", "memory.peak": "2048\n"}
    monkeypatch.setattr(measurement.Path, "read_text", lambda path: files[path.name])
    clock = iter((1_000, 6_000))
    monkeypatch.setattr(measurement, "perf_counter_ns", lambda: next(clock))

    def run():
        files["cpu.stat"] = "usage_usec 17\nuser_usec 11\n"
        return "decision"

    assert measurement.measure(run) == (
        "decision", {"wall_ns": 5_000, "cpu_usec": 7, "peak_memory_bytes": 2048},
    )


def test_assess_distinguishes_unconfirmed_witness_and_search_limits():
    corpus = load_corpus()
    case = corpus["cases"][0]
    schema = corpus["schemas"][case["schema"]]
    empty_fixture = {table["name"]: [] for table in schema["tables"]}
    assert measurement.assess({"native_verdict": "NEQ"}, empty_fixture, None, schema, case)[
        "outcome"
    ] == "unconfirmed_witness"
    partial = {"native_verdict": "NO-COUNTEREXAMPLE", "diagnostic": "partial: skipped trials"}
    assert measurement.assess(partial, None, None, schema, case) == {"outcome": "inconclusive"}
    exhausted = {"native_verdict": "UNKNOWN", "diagnostic": "no counterexample found"}
    assert measurement.assess(exhausted, None, None, schema, case) == {"outcome": "no_witness"}


def test_summary_counts_unique_cases_and_requires_all_repeats():
    cases = [
        {"id": "inequivalent", "label": "inequivalent", "tags": ["null", "count"]},
        {"id": "control", "label": "equivalent", "tags": ["count"]},
    ]
    samples = [
        {"tool": "parseval", "case": case, "outcome": outcome}
        for case, outcome in (("inequivalent", "witness"), ("inequivalent", "inconclusive"),
                              ("control", "unconfirmed_witness"))
    ]
    summary = measurement.summarize(samples, cases)["parseval"]
    assert summary["detected_cases"] == 1
    assert summary["detected_in_every_repeat"] == 0
    assert summary["controls_with_witness"] == 0
    assert summary["cases_with_inconclusive_outcome"] == 1
    assert summary["cases_with_error_or_unconfirmed_witness"] == 1
    assert summary["unstable_case_outcomes"] == 1
    assert summary["by_tag"] == {tag: {"detected": 1, "inequivalent": 1} for tag in ("count", "null")}


@pytest.mark.parametrize("version", (1, 2))
def test_recorded_matrix_covers_corpus_and_replays_witnesses(version):
    corpus = load_corpus(version)
    cases = {case["id"]: case for case in corpus["cases"]}
    path = measurement.CORPUS_PATH.with_name(f"resource-v{version}-results.json")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert (report["format"], report["version"]) == ("queryproof.benchmark-resources", "1")
    assert report["corpus_sha256"] == measurement.corpus_digest(corpus)
    assert report["repeats"] == 3
    assert Counter((s["tool"], s["case"], s["repeat"]) for s in report["samples"]) == Counter(
        product(measurement.TOOLS, cases, range(1, 4))
    )
    assert report["summary"] == measurement.summarize(report["samples"], list(cases.values()))
    for sample in report["samples"]:
        resources = sample["resources"]
        assert resources["wall_ns"] > 0
        assert resources["cpu_usec"] >= 0
        assert 0 < resources["peak_memory_bytes"] <= report["environment"]["memory_max_bytes"]
        if sample["outcome"] == "witness":
            case = cases[sample["case"]]
            schema = corpus["schemas"][case["schema"]]
            fixture = sample["witness_fixture"]
            assert sample["witness_rows"] == sum(map(len, fixture.values()))
            tables = {
                name: [[None if cell is None else int(cell) for cell in row] for row in rows]
                for name, rows in fixture.items()
            }
            replay = measurement.replay_tables(schema, case, tables)
            assert replay["fixture"] == fixture
            assert replay["diverges"]


def test_version_two_reproduces_resource_outcomes_on_shared_cases():
    v1, v2 = [
        json.loads(measurement.CORPUS_PATH.with_name(f"resource-v{version}-results.json").read_text(
            encoding="utf-8"
        ))
        for version in (1, 2)
    ]
    assert v2["search"] == v1["search"]
    assert v2["environment"]["image_id"] == v1["environment"]["image_id"]
    rerun = {(s["tool"], s["case"], s["repeat"]): s for s in v2["samples"]}
    for previous in v1["samples"]:
        sample = rerun[previous["tool"], previous["case"], previous["repeat"]]
        assert sample["outcome"] == previous["outcome"]
        assert sample["native_verdict"] == previous["native_verdict"]
        assert sample.get("limit") == previous.get("limit")
    for repeat in range(1, 4):
        case = "positive-value-excludes-seven"
        queryproof = rerun["queryproof", case, repeat]
        assert queryproof["outcome"] == "inconclusive"
        assert queryproof["limit"] == "max_fixtures"
        assert queryproof["fixtures_checked"] == 120
        for tool in ("parseval", "sqleq"):
            assert rerun[tool, case, repeat]["outcome"] == "witness"
