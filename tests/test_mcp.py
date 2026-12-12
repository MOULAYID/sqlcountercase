import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

pytest.importorskip("mcp")
import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def payload():
    return {
        "schema": json.loads((ROOT / "examples/count_null.schema.json").read_text(encoding="utf-8")),
        "left": "SELECT COUNT(*) FROM observations",
        "right": "SELECT COUNT(value) FROM observations",
    }


@asynccontextmanager
async def _connect(*args):
    paths = [str(ROOT / "src"), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
    parameters = StdioServerParameters(
        command=sys.executable, args=list(args or ("-m", "queryproof", "mcp")),
        env={"PYTHONPATH": os.pathsep.join(paths)},
    )
    with anyio.fail_after(20):
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


def _report(result):
    assert len(result.content) == 1
    assert result.content[0].type == "text"
    assert result.structuredContent == json.loads(result.content[0].text)
    return result.structuredContent


def test_stdio_tools_compare_and_replay(payload):
    async def exercise():
        async with _connect() as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert tools.keys() == {"compare_sql", "replay_witness"}
            assert all(tool.annotations.readOnlyHint and not tool.annotations.openWorldHint
                       for tool in tools.values())
            assert tools["compare_sql"].inputSchema["properties"]["max_fixtures"]["maximum"] == 1000
            assert tools["replay_witness"].inputSchema["required"] == ["witness"]

            comparison = await session.call_tool("compare_sql", payload)
            assert not comparison.isError
            report = _report(comparison)
            assert report["verdict"] == "COUNTEREXAMPLE_FOUND"
            assert report["fixtures_checked"] == 2
            witness = report["witness"]
            assert witness["fixture"] == {"observations": [[None]]}
            replay = await session.call_tool("replay_witness", {"witness": witness})
            assert not replay.isError and _report(replay)["verdict"] == "CONFIRMED"
            witness["queries"]["right"]["expected"]["rows"] = [["7"]]
            replay = await session.call_tool("replay_witness", {"witness": witness})
            assert not replay.isError
            assert _report(replay)["mismatched_sides"] == ["right"]

    anyio.run(exercise)


def test_stdio_tools_enforce_search_and_request_budgets(payload):
    async def exercise():
        async with _connect() as session:
            for settings, verdict in [
                ({"max_fixtures": 1}, "INCONCLUSIVE"),
                ({"max_rows_per_table": 0}, "NO_COUNTEREXAMPLE_FOUND"),
            ]:
                result = await session.call_tool("compare_sql", {**payload, **settings})
                assert not result.isError
                assert _report(result)["verdict"] == verdict
                assert "witness" not in result.structuredContent
            for settings, verdict in [
                ({"max_fixtures": 1001}, "INVALID_INPUT"),
                ({"left": "SELECT " + " " * (256 * 1024) + "value FROM observations"}, "INVALID_INPUT"),
                ({"witness_out": "ignored.json"}, "INVALID_INPUT"),
                ({"right": "DELETE FROM observations"}, "UNSUPPORTED"),
            ]:
                result = await session.call_tool("compare_sql", {**payload, **settings})
                assert result.isError and _report(result)["verdict"] == verdict
            result = await session.call_tool("replay_witness", {"path": "witness.json"})
            assert result.isError and _report(result)["verdict"] == "INVALID_INPUT"
            result = await session.call_tool("replay_witness", {"witness": {}})
            assert result.isError and _report(result)["verdict"] == "INVALID_WITNESS"

    anyio.run(exercise)


def test_stdio_worker_timeout_is_a_tool_error(tmp_path, payload):
    marker = tmp_path / "scratch.txt"
    probe = (
        "from pathlib import Path; import time; "
        f"Path({str(marker)!r}).write_text(str(Path.cwd()), encoding='utf-8'); time.sleep(60)"
    )
    bootstrap = (
        "from queryproof import _worker_process; "
        "_worker_process._WORKER_SECONDS = 1.5; "
        f"_worker_process._WORKER_BOOTSTRAP = {probe!r}; "
        "from queryproof.cli import main; raise SystemExit(main(['mcp']))"
    )

    async def exercise():
        async with _connect("-c", bootstrap) as session:
            result = await session.call_tool("compare_sql", payload)
            assert result.isError
            assert _report(result) == {"verdict": "INCONCLUSIVE", "limit": "worker_timeout_seconds"}
            assert not Path(marker.read_text(encoding="utf-8")).exists()

    anyio.run(exercise)


def test_stdio_connection_caps_concurrent_workers(payload):
    bootstrap = """
import time
from queryproof import mcp_server
from queryproof._worker_process import WorkerOutcome

def fake_worker(*args):
    time.sleep(0.75)
    return WorkerOutcome.RESULT, b'{"verdict":"NO_COUNTEREXAMPLE_FOUND"}'

mcp_server.run_worker = fake_worker
raise SystemExit(mcp_server.serve_mcp())
"""

    async def exercise():
        async with _connect("-c", bootstrap) as session:
            reports = []

            async def submit():
                result = await session.call_tool("compare_sql", payload)
                reports.append((result.isError, _report(result)["verdict"]))

            async with anyio.create_task_group() as tasks:
                for _ in range(5):
                    tasks.start_soon(submit)
            assert reports.count((False, "NO_COUNTEREXAMPLE_FOUND")) == 4
            assert reports.count((True, "SERVER_BUSY")) == 1

    anyio.run(exercise)
