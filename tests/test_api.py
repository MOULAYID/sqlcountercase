import http.client
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from queryproof import _worker_process, api

_SCHEMA = Path(__file__).resolve().parents[1] / "examples/count_null.schema.json"


@pytest.fixture
def payload():
    return {
        "schema": json.loads(_SCHEMA.read_text(encoding="utf-8")),
        "left": "SELECT COUNT(*) FROM observations",
        "right": "SELECT COUNT(value) FROM observations",
    }


@pytest.fixture
def server():
    with api._LocalServer(0) as listener:
        worker = threading.Thread(target=listener.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield listener
        finally:
            listener.shutdown()
            worker.join()


def _post(server, path, body=b"", *, headers=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        assert response.getheader("Content-Type") == "application/json"
        assert response.getheader("Cache-Control") == "no-store"
        return response.status, json.loads(response.read())
    finally:
        connection.close()


@pytest.mark.parametrize(("path", "mime", "marker"), [
    ("/", "text/html", b"QueryProof Playground"),
    ("/playground.css", "text/css", b".workspace"),
    ("/playground.js", "text/javascript", b"fetch("),
])
def test_playground_serves_only_packaged_assets_without_workers(server, monkeypatch, path, mime, marker):
    def forbidden(*args):
        pytest.fail("static asset started a worker")

    monkeypatch.setattr(api, "_run_worker", forbidden)
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        for method in ("GET", "HEAD"):
            connection.request(method, path)
            response = connection.getresponse()
            body = response.read()
            assert response.status == 200
            assert response.getheader("Content-Type") == f"{mime}; charset=utf-8"
            assert response.getheader("Cache-Control") == "no-store"
            assert response.getheader("X-Content-Type-Options") == "nosniff"
            if path == "/":
                policy = response.getheader("Content-Security-Policy")
                assert "default-src 'none'" in policy
                assert "connect-src 'self'" in policy
                assert "frame-ancestors 'none'" in policy
                assert "unsafe-inline" not in policy
            if method == "GET":
                assert marker in body
                assert int(response.getheader("Content-Length")) == len(body)
            else:
                assert not body
    finally:
        connection.close()


@pytest.mark.parametrize(("path", "headers", "status"), [
    ("/", {"Host": "example.invalid"}, 400),
    ("/v1/compare", {}, 404),
    ("/../api.py", {}, 404),
    ("/%2e%2e/api.py", {}, 404),
])
def test_playground_rejects_nonlocal_hosts_and_unlisted_routes(server, path, headers, status):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        assert response.status == status
        assert json.loads(response.read()) == {"verdict": "HTTP_ERROR", "status": status}
    finally:
        connection.close()


def test_compare_and_replay_over_http(server, payload):
    assert server.server_address[0] == "127.0.0.1"
    status, report = _post(server, "/v1/compare", payload)
    assert status == 200 and report["verdict"] == "COUNTEREXAMPLE_FOUND"
    assert report["fixtures_checked"] == 2
    witness = report["witness"]
    assert witness["fixture"] == {"observations": [[None]]}
    status, report = _post(server, "/v1/replay", witness)
    assert status == 200 and report["verdict"] == "CONFIRMED"
    witness["queries"]["right"]["expected"]["rows"] = [["7"]]
    status, report = _post(server, "/v1/replay", witness)
    assert status == 200 and report["verdict"] == "OBSERVATION_MISMATCH"


@pytest.mark.parametrize(
    ("options", "verdict"), [
        ({"max_rows_per_table": 0}, "NO_COUNTEREXAMPLE_FOUND"),
        ({"max_fixtures": 1}, "INCONCLUSIVE"),
    ]
)
def test_bounded_search_returns_domain_verdicts(server, payload, options, verdict):
    status, report = _post(server, "/v1/compare", {**payload, **options})
    assert status == 200 and report["verdict"] == verdict
    assert report["fixtures_checked"] == 1
    assert "witness" not in report


@pytest.mark.parametrize(("path", "body", "verdict"), [
    ("/v1/replay", b"{}", "INVALID_WITNESS"),
    ("/v1/compare", b'{"left":"one","left":"two"}', "INVALID_INPUT"),
    ("/v1/compare", b"\xff", "INVALID_INPUT"),
])
def test_invalid_documents_return_422(server, path, body, verdict):
    status, report = _post(server, path, body)
    assert status == 422 and report["verdict"] == verdict


@pytest.mark.parametrize(("change", "verdict"), [
    ({"right": "DELETE FROM observations"}, "UNSUPPORTED"),
    ({"max_fixtures": 1001}, "INVALID_INPUT"),
    ({"timeout_seconds": 4}, "INVALID_INPUT"),
    ({"max_rows_per_table": 9}, "INVALID_INPUT"),
    ({"integer_domain": [True]}, "INVALID_INPUT"),
    ({"witness_out": "ignored.json"}, "INVALID_INPUT"),
])
def test_worker_checks_admission_and_server_budget_caps(server, payload, change, verdict):
    status, report = _post(server, "/v1/compare", {**payload, **change})
    assert status == 422 and report["verdict"] == verdict


@pytest.mark.parametrize(("path", "headers", "status"), [
    ("/compare", {}, 404),
    ("/v1/compare", {"Host": "example.invalid"}, 400),
    ("/v1/compare", {"Content-Type": "text/plain"}, 415),
    ("/v1/compare", {"Content-Encoding": "gzip"}, 415),
    ("/v1/compare", {"Transfer-Encoding": "chunked"}, 400),
    ("/v1/compare", {"Content-Length": "abc"}, 400),
    ("/v1/compare", {"Content-Length": str(256 * 1024 + 1)}, 413),
    ("/v1/replay", {"Content-Length": str(8 * 1024 * 1024 + 1)}, 413),
])
def test_transport_rejects_bad_requests_before_starting_worker(server, monkeypatch, path, headers, status):
    def forbidden(*args):
        pytest.fail("invalid HTTP request started a worker")

    monkeypatch.setattr(api, "_run_worker", forbidden)
    assert _post(server, path, headers=headers)[0] == status


def test_worker_deadline_reaps_process_and_cleans_scratch(server, tmp_path, monkeypatch):
    marker = tmp_path / "scratch.txt"
    monkeypatch.setattr(_worker_process, "_WORKER_SECONDS", 1.5)
    monkeypatch.setattr(_worker_process, "_WORKER_BOOTSTRAP", (
        "from pathlib import Path; import time; "
        f"Path({str(marker)!r}).write_text(str(Path.cwd()), encoding='utf-8'); time.sleep(60)"
    ))
    status, report = _post(server, "/v1/compare", b"{}")
    assert status == 504
    assert report == {"verdict": "INCONCLUSIVE", "limit": "worker_timeout_seconds"}
    assert not Path(marker.read_text(encoding="utf-8")).exists()


def test_worker_receives_no_caller_environment_and_fails_closed(server, monkeypatch):
    monkeypatch.setenv("QUERYPROOF_TEST_SECRET", "synthetic")
    monkeypatch.setattr(_worker_process, "_WORKER_BOOTSTRAP", (
        "import os; print('{\"verdict\":\"TEST\"}') "
        "if 'QUERYPROOF_TEST_SECRET' not in os.environ else exit(8)"
    ))
    assert _post(server, "/v1/compare") == (200, {"verdict": "TEST"})
    monkeypatch.setattr(_worker_process, "_WORKER_BOOTSTRAP", "raise SystemExit(8)")
    assert _post(server, "/v1/compare") == (503, {"verdict": "WORKER_UNAVAILABLE"})


def test_server_caps_concurrent_workers(server, monkeypatch):
    started = threading.Semaphore(0)
    release = threading.Event()

    def blocked_worker(*args):
        started.release()
        assert release.wait(5)
        return 200, b'{"verdict":"TEST"}'

    monkeypatch.setattr(api, "_run_worker", blocked_worker)
    with ThreadPoolExecutor(max_workers=api._WORKERS) as pool:
        requests = [pool.submit(_post, server, "/v1/compare", b"{}") for _ in range(api._WORKERS)]
        try:
            assert all(started.acquire(timeout=3) for _ in requests)
            assert _post(server, "/v1/compare", b"{}") == (503, {"verdict": "SERVER_BUSY"})
        finally:
            release.set()
        assert all(request.result() == (200, {"verdict": "TEST"}) for request in requests)
