"""Run a bounded comparison or replay in a disposable subprocess."""

import os
import subprocess
import sys
from enum import Enum, auto
from pathlib import Path
from tempfile import TemporaryDirectory

from ._api_worker import REQUEST_LIMITS

_WORKER_SECONDS = 5
_WORKER_BOOTSTRAP = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from queryproof._api_worker import main; raise SystemExit(main(sys.argv[2]))"
)


class WorkerOutcome(Enum):
    RESULT = auto()
    REJECTED = auto()
    TIMEOUT = auto()
    UNAVAILABLE = auto()


def run_worker(operation: str, document: bytes) -> tuple[WorkerOutcome, bytes]:
    if len(document) > REQUEST_LIMITS[operation]:
        return WorkerOutcome.REJECTED, b'{"verdict":"INVALID_INPUT","message":"request body exceeds its byte limit"}'
    try:
        with TemporaryDirectory(prefix="queryproof-worker-") as directory:
            env = {"TMP": directory, "TEMP": directory, "TMPDIR": directory}
            if os.name == "nt" and "SystemRoot" in os.environ:
                env["SystemRoot"] = os.environ["SystemRoot"]
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", _WORKER_BOOTSTRAP,
                 str(Path(__file__).resolve().parents[1]), operation],
                input=document, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=directory, env=env, close_fds=True, timeout=_WORKER_SECONDS,
            )
    except subprocess.TimeoutExpired:
        return WorkerOutcome.TIMEOUT, b'{"verdict":"INCONCLUSIVE","limit":"worker_timeout_seconds"}'
    except OSError:
        return WorkerOutcome.UNAVAILABLE, b'{"verdict":"WORKER_UNAVAILABLE"}'
    outcome = {
        0: WorkerOutcome.RESULT, 1: WorkerOutcome.RESULT,
        2: WorkerOutcome.REJECTED, 3: WorkerOutcome.RESULT,
    }.get(result.returncode)
    if outcome is None or not 0 < len(result.stdout) <= REQUEST_LIMITS["replay"] + 4096:
        return WorkerOutcome.UNAVAILABLE, b'{"verdict":"WORKER_UNAVAILABLE"}'
    return outcome, result.stdout
