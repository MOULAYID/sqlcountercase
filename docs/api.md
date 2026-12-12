# Isolated comparison and replay API

Install SQLCountercase and start the local HTTP server:

```powershell
python -m pip install .
sqlcountercase serve --port 8765
```

The server listens on IPv4 loopback only. Port `0` selects a free port
and prints it to stderr. Endpoints accept `POST` with `application/json`
and an explicit `Content-Length`. Clients can use `127.0.0.1` or
`localhost` with the server port in the Host header.
Open the server root in a browser for the [local playground](playground.md).

## Compare and replay

In another PowerShell terminal at the repository root:

```powershell
$request = @{
    schema = (Get-Content examples/count_null.schema.json -Raw | ConvertFrom-Json)
    left = 'SELECT COUNT(*) FROM observations'
    right = 'SELECT COUNT(value) FROM observations'
    max_fixtures = 20
}
$result = Invoke-RestMethod -Uri http://127.0.0.1:8765/v1/compare -Method Post `
    -ContentType application/json -Body ($request | ConvertTo-Json -Depth 20 -Compress)
$result.verdict
$witness = $result.witness | ConvertTo-Json -Depth 20 -Compress
Invoke-RestMethod -Uri http://127.0.0.1:8765/v1/replay -Method Post `
    -ContentType application/json -Body $witness
```

`POST /v1/compare` takes the same typed schema and SQL fragment as the
[CLI](cli.md). It returns the verdict, number of fully compared fixtures,
and a diagnostic or [version 1 witness](witness-format.md) when
applicable. The replay endpoint takes the witness object itself as the
body and returns the replay verdict, including any differing sides.
Replay requires the witness's recorded SQLite version.

| Comparison option | Default | Accepted values |
|---|---:|---|
| `max_fixtures` | 100 | Integers from 0 to 1,000 |
| `timeout_seconds` | 2 | Positive numbers up to 3 |
| `max_rows_per_table` | 2 | Integers from 0 to 8 |
| `integer_domain` | `[-1,0,1]` | 1–32 distinct signed 64-bit integers |

| HTTP status | Meaning |
|---|---|
| 200 | Comparison or replay returned a domain verdict. Inspect `verdict` for a counterexample, exhausted search, replay mismatch, or an engine/search limit. |
| 400, 404, 408, 411, 413, 415, 417 | Invalid framing, unknown endpoint, upload deadline, missing length, oversized body, unsupported media type, or unsupported expectation. |
| 422 | The worker rejected the request, witness, or SQL, or reported an execution failure. |
| 503 | All worker slots are busy, or a worker failed to return a result. |
| 504 | The host stopped the worker at its deadline. The result is `INCONCLUSIVE`. |

A completed finite search without a witness establishes only that the
queries agreed on the examined fixtures.

## Isolation and limits

The HTTP process checks framing and body sizes (256 KiB for comparisons,
8 MiB for replay). A fresh Python worker parses each request and uses
the disposable SQLite adapter. Workers receive only the request body
and the selected operation, use a temporary working directory and a
minimal environment, and return JSON over stdout. A five-second parent
deadline kills and reaps a worker that fails to return and removes its
scratch directory. Linux workers also cap address space at 256 MiB and
CPU time at five seconds and disable core dumps.

The server supports eight concurrent connections and at most four
workers. At worker capacity a fully read request can receive HTTP 503.
Connections above the connection limit are closed. Headers have a
socket inactivity timeout, and uploads have a three-second deadline.
Only synthetic fixtures are expected, and responses are marked
`Cache-Control: no-store`.

This is a local service. Public deployment would require authentication,
network and filesystem restrictions, and a production HTTP server.
Worker processes run under the server's OS identity. Windows does not
apply the Linux CPU and address-space limits.
[Python HTTP server guidance](https://docs.python.org/3/library/http.server.html)
· [Worker timeout behavior](https://docs.python.org/3/library/subprocess.html)

## Verification

The full suite passed 603 tests on Windows, including live PostgreSQL
parity. API tests covered comparison, replay, invalid requests, body
limits, overload, worker failure, and timeout cleanup. A network-disabled
Linux container smoke-tested the CLI server and both endpoints and
confirmed the effective Linux worker limits.
