# Local SQLCountercase MCP server

Install the optional MCP integration from the repository root:

```powershell
python -m pip install ".[mcp]"
```

Configure your MCP client to launch `sqlcountercase mcp` over stdio.
For clients that use an `mcpServers` mapping:

```json
{
  "mcpServers": {
    "queryproof": {
      "command": "queryproof",
      "args": ["mcp"]
    }
  }
}
```

If the client uses a different PATH, set `command` to the absolute path
of the installed SQLCountercase executable. You can also use your Python
executable with `["-m", "queryproof", "mcp"]` as its arguments. The
client starts and stops the server. The MCP connection uses pipes and
does not require the HTTP server.
The [SQLCountercase VS Code extension](vscode.md) is a desktop client for
these tools.

## Compare SQL and replay witnesses

Call `compare_sql` with a typed fixture schema and two SELECTs:

```json
{
  "schema": {
    "tables": [
      {
        "name": "observations",
        "columns": [{"name": "value", "type": "INTEGER", "nullable": true}],
        "primary_key": null,
        "foreign_keys": []
      }
    ]
  },
  "left": "SELECT COUNT(*) FROM observations",
  "right": "SELECT COUNT(value) FROM observations",
  "max_fixtures": 20
}
```

This example finds a NULL fixture where the counts differ. The tool
returns a verdict, the number of fixtures checked, and a
[version 1 witness](witness-format.md) in `witness`. Call
`replay_witness` with `{"witness": …}`, replacing the ellipsis with
that object. The replay result reports whether both observations were
confirmed and identifies any mismatched sides. It requires the exact
SQLite version recorded in the witness.

The MCP response includes both structured content and equivalent
JSON text. A counterexample or replay mismatch is a successful tool
call with a domain verdict. Invalid inputs, unsupported SQL, worker
failure, or a hard worker timeout set the MCP `isError` flag. An
engine or search limit can return an ordinary `INCONCLUSIVE` verdict.
An exhausted search only reports agreement on the fixtures checked.

## Bounds and isolation

The tools use the [comparison options and limits](api.md#compare-and-replay)
from the local HTTP API, including the 256 KiB serialized comparison
body limit and 8 MiB witness limit. If you supply `integer_domain`, use
a client that preserves the JSON integer values you intend to test.

Each tool call uses a separate SQLite worker with a five-second parent
deadline and Linux address-space and CPU caps. At most four workers run
per server. A fifth simultaneous call receives `SERVER_BUSY`.
The tools accept inline data and return inline results. Export a witness
from the client if you need a saved copy. The server is intended for a
trusted local client and synthetic inputs. SDK stdio framing precedes
the tool payload checks.
[Official MCP Python SDK 1.x documentation](https://py.sdk.modelcontextprotocol.io/v1/)

## Run the stdio tests

```powershell
python -m pip install ".[test]"
python -m pytest -q tests/test_mcp.py
```

D31 passed all 615 tests, including live PostgreSQL parity and stdio
tests for discovery, comparison, replay, invalid inputs, overload,
and timeout cleanup. The installed Windows executable also passed
a discovery and compare/replay smoke test with MCP Python SDK 1.30.0.
