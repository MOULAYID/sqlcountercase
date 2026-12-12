import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from queryproof import dbt

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "examples" / "count_null.schema.json"
LEFT = "SELECT COUNT(*) FROM observations"
RIGHT = "SELECT COUNT(value) FROM observations"
MODEL = "model.regression.count_observations"
MANIFEST_VERSION = "https://schemas.getdbt.com/dbt/manifest/v12.json"


def cli(*args):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run(
        [sys.executable, "-m", "queryproof", *map(str, args)],
        env=env, capture_output=True, text=True, timeout=15,
    )


def compare(*args, schema=SCHEMA, left=LEFT, right=RIGHT):
    return cli("compare", "--schema", schema, "--left", left, "--right", right, *args)


def _dbt_manifest(code, **node_fields):
    return {
        "metadata": {"dbt_schema_version": MANIFEST_VERSION},
        "nodes": {MODEL: {
            "unique_id": MODEL,
            "resource_type": "model",
            "language": "sql",
            "compiled": True,
            "compiled_code": code,
            "raw_code": "{{ sql_to_compile() }}",
            "compiled_path": "unused/target/compiled/model.sql",
            **node_fields,
        }},
    }


@pytest.fixture
def dbt_artifacts(tmp_path):
    baseline = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    baseline.write_text(json.dumps(_dbt_manifest(LEFT)), encoding="utf-8")
    candidate.write_text(json.dumps(_dbt_manifest(RIGHT)), encoding="utf-8")
    return baseline, candidate


def _compare_dbt(artifacts, *flags, model=MODEL):
    baseline, candidate = artifacts
    return cli(
        "dbt-compare", "--schema", SCHEMA, "--baseline-manifest", baseline,
        "--candidate-manifest", candidate, "--model", model, *flags,
    )


def test_mcp_cli_without_optional_sdk_prints_install_hint_to_stderr():
    result = subprocess.run(
        [sys.executable, "-S", "-m", "queryproof", "mcp"],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Install queryproof[mcp]" in result.stderr


def test_dbt_compare_uses_compiled_sql_and_writes_replayable_witness(dbt_artifacts, tmp_path):
    witness = tmp_path / "dbt.witness.json"
    result = _compare_dbt(dbt_artifacts, "--witness-out", witness)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["verdict"] == "COUNTEREXAMPLE_FOUND"
    assert report["witness"]["fixture"] == {"observations": [[None]]}
    assert report["dbt"] == {
        "model": MODEL,
        **{
            f"{role}_manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest()
            for role, path in zip(("baseline", "candidate"), dbt_artifacts)
        },
    }
    replay = cli("replay", witness)
    assert replay.returncode == 0
    assert json.loads(replay.stdout)["verdict"] == "CONFIRMED"


@pytest.mark.parametrize(
    ("flags", "status", "verdict"),
    [(("--max-fixtures", "1"), 3, "INCONCLUSIVE"),
     (("--max-rows-per-table", "0"), 0, "NO_COUNTEREXAMPLE_FOUND")],
)
def test_dbt_compare_respects_search_budgets(dbt_artifacts, tmp_path, flags, status, verdict):
    witness = tmp_path / "unused.json"
    result = _compare_dbt(dbt_artifacts, *flags, "--witness-out", witness)
    assert result.returncode == status
    assert json.loads(result.stdout)["verdict"] == verdict
    assert not witness.exists()


@pytest.mark.parametrize(
    ("fields", "message"),
    [({"compiled": False}, "has no compiled SQL"), ({"compiled_code": None}, "has no compiled SQL"),
     ({"language": "python"}, "must use SQL"), ({"resource_type": "test"}, "inconsistent model identity"),
     ({"unique_id": "model.other.name"}, "inconsistent model identity")],
)
def test_dbt_compare_rejects_noncompiled_or_invalid_model(dbt_artifacts, fields, message):
    dbt_artifacts[1].write_text(json.dumps(_dbt_manifest(RIGHT, **fields)), encoding="utf-8")
    result = _compare_dbt(dbt_artifacts)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["verdict"] == "INVALID_INPUT"
    assert report["message"].startswith("candidate manifest:")
    assert message in report["message"]


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"\xff", "malformed UTF-8"), (b'{"nodes":{},"nodes":{}}', "duplicate"),
     (b'{"metadata":{"dbt_schema_version":"v11"}}', "schema version v12")],
)
def test_dbt_compare_rejects_invalid_manifest(dbt_artifacts, data, message):
    dbt_artifacts[0].write_bytes(data)
    result = _compare_dbt(dbt_artifacts)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["verdict"] == "INVALID_INPUT"
    assert report["message"].startswith("baseline manifest:")
    assert message in report["message"]


@pytest.mark.parametrize(("model", "message"), [
    ("count_observations", "full dbt model unique ID"), ("model.other.name", "absent"),
])
def test_dbt_compare_requires_an_exact_model_id(dbt_artifacts, model, message):
    result = _compare_dbt(dbt_artifacts, model=model)
    assert result.returncode == 2
    assert message in json.loads(result.stdout)["message"]


def test_dbt_compare_keeps_sql_admission(dbt_artifacts):
    sql = 'SELECT value FROM "database"."main"."observations"'
    dbt_artifacts[1].write_text(json.dumps(_dbt_manifest(sql)), encoding="utf-8")
    result = _compare_dbt(dbt_artifacts)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["verdict"] == "UNSUPPORTED"
    assert report["diagnostic"]["side"] == "right"
    assert report["fixtures_checked"] == 0


def test_dbt_manifest_size_limit(dbt_artifacts, monkeypatch):
    monkeypatch.setattr(dbt, "_MANIFEST_MAX_BYTES", 1)
    with pytest.raises(ValueError, match="32 MiB input limit"):
        dbt._read_compiled_model(dbt_artifacts[0], MODEL)


def test_compare_writes_a_replayable_witness_without_overwriting(tmp_path):
    path = tmp_path / "count.witness.json"
    result = compare("--witness-out", path)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["verdict"] == "COUNTEREXAMPLE_FOUND"
    assert report["fixtures_checked"] == 2
    assert report["witness"]["fixture"] == {"observations": [[None]]}
    encoded = path.read_bytes()
    assert json.loads(encoded) == report["witness"]

    replay = cli("replay", path)
    assert replay.returncode == 0
    assert json.loads(replay.stdout)["verdict"] == "CONFIRMED"

    existing = compare("--witness-out", path, left=RIGHT, right=LEFT)
    assert existing.returncode == 2
    assert json.loads(existing.stdout)["verdict"] == "IO_ERROR"
    assert path.read_bytes() == encoded


@pytest.mark.parametrize(
    ("flags", "code", "verdict", "checked"),
    [
        (("--max-rows-per-table", 0, "--max-fixtures", 1), 0, "NO_COUNTEREXAMPLE_FOUND", 1),
        (("--max-fixtures", 1), 3, "INCONCLUSIVE", 1),
    ],
)
def test_compare_distinguishes_exhaustion_and_budget(flags, code, verdict, checked, tmp_path):
    path = tmp_path / "unused.json"
    result = compare(*flags, "--witness-out", path)
    assert result.returncode == code
    report = json.loads(result.stdout)
    assert report["verdict"] == verdict
    assert report["fixtures_checked"] == checked
    if code == 3:
        assert report["diagnostic"]["limit"] == "max_fixtures"
    assert not path.exists()


def test_compare_custom_integer_domain_can_find_literal_exclusion():
    result = compare(
        "--integer-domain=-1,0,1,7", "--max-rows-per-table", 1,
        left="SELECT value FROM observations WHERE 0 < value",
        right="SELECT value FROM observations WHERE 0 < value AND value <> 7",
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["witness"]["fixture"] == {"observations": [["7"]]}


def test_compare_rejects_unsupported_sql_before_comparing_fixtures():
    result = compare(right="DELETE FROM observations")
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["verdict"] == "UNSUPPORTED"
    assert report["fixtures_checked"] == 0
    assert report["diagnostic"]["side"] == "right"


@pytest.mark.parametrize("flags", [("--timeout-seconds", "nan"), ("--integer-domain=0,0",)])
def test_compare_reports_invalid_budget_or_domain(flags):
    result = compare(*flags)
    assert result.returncode == 2
    assert json.loads(result.stdout)["verdict"] == "INVALID_INPUT"


def test_compare_reports_invalid_schema(tmp_path):
    schema = tmp_path / "invalid.json"
    schema.write_text('{"tables":[],"tables":[]}', encoding="utf-8")
    result = compare(schema=schema)
    assert result.returncode == 2
    assert json.loads(result.stdout)["verdict"] == "INVALID_INPUT"


@pytest.mark.parametrize(
    ("change", "code", "verdict", "sides"),
    [
        ("rows", 1, "OBSERVATION_MISMATCH", ["left"]),
        ("engine", 2, "ENGINE_MISMATCH", []),
        ("version", 2, "UNSUPPORTED_VERSION", []),
    ],
)
def test_replay_preserves_witness_mismatch_status(change, code, verdict, sides, tmp_path):
    witness = json.loads(compare().stdout)["witness"]
    if change == "rows":
        witness["queries"]["left"]["expected"]["rows"] = [["2"]]
    elif change == "engine":
        witness["engine"]["version"] = "0.0.0"
    else:
        witness["version"] = "999"
    path = tmp_path / "witness.json"
    path.write_text(json.dumps(witness), encoding="utf-8")
    result = cli("replay", path)
    assert result.returncode == code
    report = json.loads(result.stdout)
    assert report["verdict"] == verdict
    assert report["mismatched_sides"] == sides


def test_replay_reports_oversized_input_as_inconclusive(tmp_path):
    path = tmp_path / "large.json"
    with path.open("wb") as stream:
        stream.seek(8 * 1024 * 1024)
        stream.write(b" ")
    result = cli("replay", path)
    assert result.returncode == 3
    report = json.loads(result.stdout)
    assert report["verdict"] == "INCONCLUSIVE"
    assert report["limit"] == "max_bytes"
