"""Local stdio MCP tools backed by QueryProof's isolated execution worker."""

import json

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

import anyio

from ._worker_process import WorkerOutcome, run_worker

_OPERATIONS = {"compare_sql": "compare", "replay_witness": "replay"}
_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["verdict"],
    "properties": {"verdict": {"type": "string"}},
}
_COMPARE_SCHEMA = {
    "type": "object",
    "required": ["schema", "left", "right"],
    "additionalProperties": False,
    "properties": {
        "schema": {
            "type": "object",
            "description": "Typed fixture schema with tables, integer columns, nullability and keys.",
            "required": ["tables"],
            "additionalProperties": False,
            "properties": {"tables": {"type": "array", "items": {"type": "object"}}},
        },
        "left": {"type": "string", "description": "Baseline SELECT."},
        "right": {"type": "string", "description": "Candidate SELECT."},
        "max_fixtures": {"type": "integer", "minimum": 0, "maximum": 1000, "default": 100},
        "timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": 3, "default": 2},
        "max_rows_per_table": {"type": "integer", "minimum": 0, "maximum": 8, "default": 2},
        "integer_domain": {
            "type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 32,
            "uniqueItems": True, "default": [-1, 0, 1],
            "description": "Distinct signed 64-bit integers. Nullable columns also get NULL.",
        },
    },
}
_REPLAY_SCHEMA = {
    "type": "object",
    "required": ["witness"],
    "additionalProperties": False,
    "properties": {
        "witness": {"type": "object", "description": "The version 1 witness object from compare_sql."},
    },
}


def _result(report: dict, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(report, separators=(",", ":")))],
        structuredContent=report,
        isError=error,
    )


def _invalid(message: str) -> types.CallToolResult:
    return _result({"verdict": "INVALID_INPUT", "message": message}, error=True)


def _build_server() -> Server:
    server = Server("QueryProof")
    annotations = types.ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    )
    slots = anyio.CapacityLimiter(4)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name="compare_sql",
                description="Search bounded synthetic SQLite fixtures for a result difference between two SELECTs.",
                inputSchema=_COMPARE_SCHEMA, outputSchema=_OUTPUT_SCHEMA, annotations=annotations,
            ),
            types.Tool(
                name="replay_witness",
                description="Verify both recorded observations of a version 1 witness on the local SQLite engine.",
                inputSchema=_REPLAY_SCHEMA, outputSchema=_OUTPUT_SCHEMA, annotations=annotations,
            ),
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
        # Validate in the shared bounded worker so HTTP and MCP use the same contract.
        operation = _OPERATIONS.get(name)
        if operation is None:
            return _invalid("unknown QueryProof tool")
        if operation == "replay":
            if arguments.keys() != {"witness"} or not isinstance(arguments["witness"], dict):
                return _invalid("replay_witness requires one witness object")
            arguments = arguments["witness"]
        try:
            slots.acquire_nowait()
        except anyio.WouldBlock:
            return _result({"verdict": "SERVER_BUSY"}, error=True)
        try:
            try:
                document = json.dumps(arguments, allow_nan=False, ensure_ascii=False,
                                      separators=(",", ":")).encode("utf-8")
            except (ValueError, RecursionError):
                return _invalid("tool arguments must be valid UTF-8 JSON")
            outcome, body = await anyio.to_thread.run_sync(run_worker, operation, document)
        finally:
            slots.release()
        return _result(json.loads(body), error=outcome is not WorkerOutcome.RESULT)

    return server


async def _serve_stdio() -> None:
    server = _build_server()
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


def serve_mcp() -> int:
    """Run the local MCP server until the client closes stdio."""
    try:
        anyio.run(_serve_stdio)
    except KeyboardInterrupt:
        return 0
    return 0
