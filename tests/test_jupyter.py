import json

import pytest

from queryproof import Column, Schema, SearchBudget, SQLiteLimits, Table, WitnessError, loads_witness
from queryproof.jupyter import compare_sql, replay

BASELINE = "SELECT COUNT(*) FROM observations"
CANDIDATE = "SELECT COUNT(value) FROM observations"


@pytest.fixture
def schema():
    return Schema((Table("observations", (Column("value", nullable=True),)),))


def test_notebook_report_saves_replayable_witness_without_overwriting(schema, tmp_path):
    comparison = compare_sql(schema, BASELINE, CANDIDATE)
    assert comparison.verdict == "COUNTEREXAMPLE_FOUND"
    assert comparison.data["fixtures_checked"] == 2
    witness = comparison.witness
    assert witness["fixture"] == {"observations": [[None]]}
    path = comparison.save_witness(tmp_path / "count.witness.json")
    saved = path.read_bytes()
    assert loads_witness(saved).expected.fixture["observations"] == ((None,),)
    for source in (path, saved, saved.decode("utf-8")):
        assert replay(source).verdict == "CONFIRMED"
    with pytest.raises(FileExistsError):
        comparison.save_witness(path)
    assert path.read_bytes() == saved


def test_notebook_rich_display_preserves_report_and_has_a_plain_summary(schema):
    comparison = compare_sql(schema, BASELINE, CANDIDATE)
    bundle = comparison._repr_mimebundle_()
    assert bundle["application/json"] == comparison.data
    assert json.loads(bundle["text/plain"])["verdict"] == comparison.verdict
    assert comparison._repr_mimebundle_(include={"application/json"}) == {
        "application/json": comparison.data
    }
    assert comparison._repr_mimebundle_(exclude={"application/json"}) == {
        "text/plain": bundle["text/plain"]
    }


def test_notebook_does_not_export_an_invalid_edited_witness(schema, tmp_path):
    comparison = compare_sql(schema, BASELINE, CANDIDATE)
    comparison.witness["version"] = "2"
    path = tmp_path / "invalid.json"
    with pytest.raises(WitnessError, match="unsupported witness version"):
        comparison.save_witness(path)
    assert not path.exists()


@pytest.mark.parametrize(
    ("options", "expected", "checked"),
    [
        ({"budget": SearchBudget(max_fixtures=1)}, "INCONCLUSIVE", 1),
        ({"max_rows_per_table": 0}, "NO_COUNTEREXAMPLE_FOUND", 1),
        ({"limits": SQLiteLimits(max_result_rows=0)}, "INCONCLUSIVE", 0),
    ],
)
def test_notebook_preserves_budgets_and_nonwitness_verdicts(schema, options, expected, checked, tmp_path):
    comparison = compare_sql(schema, BASELINE, CANDIDATE, **options)
    assert comparison.verdict == expected
    assert comparison.data["fixtures_checked"] == checked
    assert comparison.witness is None
    path = tmp_path / "nothing.json"
    with pytest.raises(ValueError, match="no counterexample witness"):
        comparison.save_witness(path)
    assert not path.exists()


def test_notebook_replays_mismatches_and_limits_witness_file_reads(schema, tmp_path):
    comparison = compare_sql(schema, BASELINE, CANDIDATE)
    path = tmp_path / "changed.json"
    comparison.witness["queries"]["right"]["expected"]["rows"] = [["7"]]
    comparison.save_witness(path)
    result = replay(path)
    assert result.verdict == "OBSERVATION_MISMATCH"
    assert result.data["mismatched_sides"] == ("right",)

    with path.open("wb") as stream:
        stream.truncate(8 * 1024 * 1024 + 1)
    result = replay(path)
    assert result.verdict == "INCONCLUSIVE"
    assert result.data["limit"] == "max_bytes"
