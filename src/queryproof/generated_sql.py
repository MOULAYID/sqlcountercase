"""Isolated validation and witness confirmation for generated SQL artifacts."""

import hashlib
import json
import stat
from pathlib import Path

from ._worker_process import WorkerOutcome, run_worker

_SQL_INPUT_BYTES = 64 * 1024


def _read_sql_artifact(path: Path, role: str, *, fenced: bool = False) -> tuple[str, str]:
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"{role} artifact must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(_SQL_INPUT_BYTES + 1)
    if len(raw) > _SQL_INPUT_BYTES:
        raise ValueError(f"{role} artifact exceeds the 64 KiB input limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeError as error:
        raise ValueError(f"{role} artifact must contain UTF-8 text") from error
    if fenced:
        lines = text.strip(" \t\r\n").splitlines(keepends=True)
        if (
            len(lines) < 3
            or lines[0].strip(" \t\r\n").lower() != "```sql"
            or lines[-1].strip(" \t\r\n") != "```"
            or any(line.lstrip(" \t").startswith("```") for line in lines[1:-1])
        ):
            raise ValueError(f"{role} artifact must contain exactly one SQL fence and no surrounding prose")
        text = "".join(lines[1:-1])
    if not text.strip():
        raise ValueError(f"{role} artifact has no SQL")
    return text, hashlib.sha256(raw).hexdigest()


def _worker_report(operation: str, request: dict) -> tuple[WorkerOutcome, dict]:
    document = json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    outcome, response = run_worker(operation, document)
    return outcome, json.loads(response)


def _validate_generated_report(request: dict) -> tuple[dict, int]:
    outcome, report = _worker_report("compare", request)
    if outcome is WorkerOutcome.TIMEOUT:
        return report, 3
    if outcome is not WorkerOutcome.RESULT:
        return report, 2
    if report["verdict"] != "COUNTEREXAMPLE_FOUND":
        return report, {"NO_COUNTEREXAMPLE_FOUND": 0, "INCONCLUSIVE": 3}.get(report["verdict"], 2)

    witness = report.pop("witness")
    outcome, replay_report = _worker_report("replay", witness)
    report["replay"] = replay_report
    if outcome is WorkerOutcome.RESULT and replay_report["verdict"] == "CONFIRMED":
        report["witness"] = witness
        return report, 1

    report["comparison_verdict"] = report["verdict"]
    inconclusive = replay_report["verdict"] == "INCONCLUSIVE"
    report["verdict"] = "INCONCLUSIVE" if inconclusive else "EXECUTION_ERROR"
    return report, 3 if inconclusive else 2
