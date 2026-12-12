import hashlib
import json
from pathlib import Path

import pytest

from queryproof import generated_sql
from queryproof._worker_process import WorkerOutcome
from queryproof.cli import main

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "examples/count_null.schema.json"
EXAMPLE = ROOT / "examples/ai_sql_validation"


def _validate(capsys, *args, baseline=EXAMPLE / "baseline.sql", candidate=EXAMPLE / "candidate.md",
              candidate_format="fenced"):
    status = main([
        "validate-generated", "--schema", str(SCHEMA), "--baseline", str(baseline), "--candidate", str(candidate),
        "--candidate-format", candidate_format, *map(str, args),
    ])
    return status, json.loads(capsys.readouterr().out)


def test_generated_workflow_confirms_witness_before_export(capsys, tmp_path):
    witness = tmp_path / "review.witness.json"
    status, report = _validate(capsys, "--witness-out", witness)
    assert status == 1
    assert report["verdict"] == "COUNTEREXAMPLE_FOUND"
    assert report["fixtures_checked"] == 2
    assert report["replay"]["verdict"] == "CONFIRMED"
    exported = json.loads(witness.read_bytes())
    assert exported == report["witness"]
    assert exported["fixture"] == {"observations": [[None]]}
    assert exported["queries"]["left"]["expected"]["rows"] == [["0"]]
    assert exported["queries"]["right"]["expected"]["rows"] == [["1"]]

    provenance = report["validation"]
    assert provenance["baseline_sha256"] == hashlib.sha256((EXAMPLE / "baseline.sql").read_bytes()).hexdigest()
    assert provenance["candidate_sha256"] == hashlib.sha256((EXAMPLE / "candidate.md").read_bytes()).hexdigest()
    assert provenance["candidate_sql_sha256"] == hashlib.sha256(
        exported["queries"]["right"]["sql"].encode("utf-8")
    ).hexdigest()
    assert provenance["schema_sha256"] == hashlib.sha256(SCHEMA.read_bytes()).hexdigest()
    assert provenance["sqlite_version"] == exported["engine"]["version"]
    assert provenance["candidate_format"] == "fenced"
    assert provenance["search"] == {
        "max_fixtures": 100, "timeout_seconds": 2, "max_rows_per_table": 2, "integer_domain": [-1, 0, 1],
    }

    assert main(["replay", str(witness)]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "CONFIRMED"
    saved = witness.read_bytes()
    status, report = _validate(capsys, "--witness-out", witness)
    assert status == 2 and report["verdict"] == "IO_ERROR"
    assert witness.read_bytes() == saved


def test_generated_workflow_exhausts_search_for_revised_sql(capsys, tmp_path):
    path = tmp_path / "unused.json"
    status, report = _validate(
        capsys, "--witness-out", path, candidate=EXAMPLE / "revised.sql", candidate_format="sql",
    )
    assert status == 0 and report["verdict"] == "NO_COUNTEREXAMPLE_FOUND"
    assert report["fixtures_checked"] > 1
    assert "witness" not in report and "replay" not in report
    assert not path.exists()


def test_generated_workflow_distinguishes_budget_exhaustion(capsys, tmp_path):
    path = tmp_path / "unused.json"
    status, report = _validate(capsys, "--max-fixtures", 1, "--witness-out", path)
    assert status == 3 and report["verdict"] == "INCONCLUSIVE"
    assert report["diagnostic"]["limit"] == "max_fixtures"
    assert report["fixtures_checked"] == 1
    assert "witness" not in report and "replay" not in report
    assert not path.exists()


@pytest.mark.parametrize(("flag", "value"), [
    ("--timeout-seconds", 4), ("--max-fixtures", 1001), ("--max-rows-per-table", 9),
])
def test_generated_workflow_enforces_worker_budget_caps(capsys, flag, value):
    status, report = _validate(capsys, flag, value)
    assert status == 2 and report["verdict"] == "INVALID_INPUT"
    assert "witness" not in report


@pytest.mark.parametrize("text", [
    "Here is the SQL:\n```sql\nSELECT 1 FROM observations\n```",
    "```sql\nSELECT 1 FROM observations\n```\nTrailing prose",
    "```sql\nSELECT 1 FROM observations\n```\n```sql\nSELECT 2 FROM observations\n```",
    "```python\nSELECT 1 FROM observations\n```",
    "```sql\nSELECT 1 FROM observations",
])
def test_generated_workflow_rejects_ambiguous_fences_before_starting_worker(capsys, tmp_path, monkeypatch, text):
    def forbidden(*args):
        pytest.fail("malformed generated text started a SQL worker")

    monkeypatch.setattr(generated_sql, "run_worker", forbidden)
    candidate = tmp_path / "response.md"
    candidate.write_text(text, encoding="utf-8")
    status, report = _validate(capsys, candidate=candidate)
    assert status == 2 and report["verdict"] == "INVALID_INPUT"
    assert "exactly one SQL fence" in report["message"]


@pytest.mark.parametrize(("data", "message"), [
    (b"\xff", "UTF-8"), (b"x" * (64 * 1024 + 1), "64 KiB"), (b" \r\n", "no SQL"),
], ids=["invalid-utf8", "oversized", "empty"])
def test_generated_workflow_rejects_invalid_candidate_artifacts(capsys, tmp_path, data, message):
    candidate = tmp_path / "candidate.sql"
    candidate.write_bytes(data)
    status, report = _validate(capsys, candidate=candidate, candidate_format="sql")
    assert status == 2 and report["verdict"] == "INVALID_INPUT"
    assert message in report["message"]


@pytest.mark.parametrize(("role", "sql", "side"), [
    ("baseline", "DELETE FROM observations", "left"),
    ("candidate", "SELECT COUNT(*) FROM observations; DELETE FROM observations", "right"),
])
def test_generated_workflow_admits_only_one_supported_select(capsys, tmp_path, role, sql, side):
    artifact = tmp_path / f"{role}.sql"
    artifact.write_text(sql, encoding="utf-8")
    inputs = {role: artifact}
    if role == "candidate":
        inputs["candidate_format"] = "sql"
    status, report = _validate(capsys, **inputs)
    assert status == 2 and report["verdict"] == "UNSUPPORTED"
    assert report["fixtures_checked"] == 0
    assert report["diagnostic"]["side"] == side


def test_generated_fence_preserves_inner_utf8_sql_bytes(tmp_path):
    artifact = tmp_path / "response.md"
    sql = " SELECT COUNT(*)\r\nFROM observations;\r\n"
    raw = ("\r\n```SQL\r\n" + sql + "```\r\n").encode("utf-8")
    artifact.write_bytes(raw)
    assert generated_sql._read_sql_artifact(artifact, "candidate", fenced=True) == (
        sql, hashlib.sha256(raw).hexdigest(),
    )


@pytest.mark.parametrize(("outcome", "replay_verdict", "status", "verdict"), [
    (WorkerOutcome.RESULT, "OBSERVATION_MISMATCH", 2, "EXECUTION_ERROR"),
    (WorkerOutcome.TIMEOUT, "INCONCLUSIVE", 3, "INCONCLUSIVE"),
])
def test_generated_workflow_never_exposes_unconfirmed_witness(
    capsys, tmp_path, monkeypatch, outcome, replay_verdict, status, verdict,
):
    real_worker = generated_sql.run_worker

    def failed_replay(operation, document):
        if operation == "replay":
            assert json.loads(document)["format"] == "queryproof.witness"
            return outcome, json.dumps({"verdict": replay_verdict}).encode("utf-8")
        return real_worker(operation, document)

    monkeypatch.setattr(generated_sql, "run_worker", failed_replay)
    path = tmp_path / "unconfirmed.json"
    actual_status, report = _validate(capsys, "--witness-out", path)
    assert actual_status == status and report["verdict"] == verdict
    assert report["comparison_verdict"] == "COUNTEREXAMPLE_FOUND"
    assert report["replay"]["verdict"] == replay_verdict
    assert "witness" not in report and not path.exists()
