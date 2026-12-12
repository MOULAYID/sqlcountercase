"""Handle one bounded request inside a disposable API worker."""

import json
import sys

from ._reports import compare_report, replay_report
from .search import SearchBudget
from .witness import _DEFAULT_MAX_BYTES, _decode_schema, _reject_constant, _unique_members

REQUEST_LIMITS = {"compare": 256 * 1024, "replay": _DEFAULT_MAX_BYTES}
_REQUIRED = {"schema", "left", "right"}
_OPTIONAL = {"max_fixtures", "timeout_seconds", "max_rows_per_table", "integer_domain"}


def _compare(document: bytes) -> tuple[dict, int]:
    try:
        request = json.loads(
            document.decode("utf-8"), object_pairs_hook=_unique_members, parse_constant=_reject_constant
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("malformed UTF-8 comparison JSON") from error
    if type(request) is not dict or not _REQUIRED <= request.keys() <= _REQUIRED | _OPTIONAL:
        raise ValueError("invalid comparison request fields")
    if any(type(request[side]) is not str for side in ("left", "right")):
        raise ValueError("left and right must be SQL strings")
    fixtures = request.get("max_fixtures", 100)
    timeout = request.get("timeout_seconds", 2)
    rows = request.get("max_rows_per_table", 2)
    domain = request.get("integer_domain", [-1, 0, 1])
    if type(fixtures) is not int or not 0 <= fixtures <= 1000:
        raise ValueError("max_fixtures must be an integer between 0 and 1000")
    if type(timeout) not in (int, float) or not 0 < timeout <= 3:
        raise ValueError("timeout_seconds must be positive and at most 3")
    if type(rows) is not int or not 0 <= rows <= 8:
        raise ValueError("max_rows_per_table must be an integer between 0 and 8")
    if type(domain) is not list or not 1 <= len(domain) <= 32:
        raise ValueError("integer_domain must be an array of 1 to 32 integers")
    return compare_report(
        _decode_schema(request["schema"]), request["left"], request["right"],
        budget=SearchBudget(fixtures, timeout), max_rows_per_table=rows, integer_domain=tuple(domain),
    )


def _limit_linux_worker() -> None:
    if not sys.platform.startswith("linux"):
        return
    import resource

    for kind, maximum in (
        (resource.RLIMIT_AS, 256 * 1024 * 1024), (resource.RLIMIT_CPU, 5), (resource.RLIMIT_CORE, 0),
    ):
        existing = resource.getrlimit(kind)
        limit = min([maximum, *(value for value in existing if value != resource.RLIM_INFINITY)])
        resource.setrlimit(kind, (limit, limit))


def main(operation: str) -> int:
    """Read one request from stdin and write one JSON result to stdout."""
    _limit_linux_worker()
    maximum = REQUEST_LIMITS[operation]
    document = sys.stdin.buffer.read(maximum + 1)
    try:
        if len(document) > maximum:
            raise ValueError("request body exceeds its byte limit")
        report, status = (_compare if operation == "compare" else replay_report)(document)
    except ValueError as error:
        report, status = {"verdict": "INVALID_INPUT", "message": str(error)}, 2
    sys.stdout.buffer.write(json.dumps(report, separators=(",", ":")).encode("ascii"))
    return status
