# Security

The local SQLite adapter validates and snapshots synthetic fixtures, admits
SQL through a single-statement parser, and loads rows with bound parameters.
Each connection uses query-only mode and a default-deny authorizer for the
query phase. The [adapter contract](docs/sqlite-execution.md) describes the
input, output, page, instruction, and wall-clock budgets.

The witness reader caps UTF-8 bytes before decoding and validates closed
versioned fields before replay. Local replay admits both stored SELECTs
and checks the recorded engine version before opening a database.

The [loopback API](docs/api.md) runs each operation in a disposable
process with an independent parent deadline and Linux CPU and address-space
limits. The local playground uses the same API. The server exposes a
fixed list of packaged assets and restricts playground scripts, styles,
and network requests to the local origin. The local adapter's page
budget applies to the main database, and its time budget is cooperative.
Public hosting still requires
filesystem and network restrictions, cross-platform OS limits where
applicable, and independent deployment review.

The [local MCP server](docs/mcp.md) exposes the same bounded worker
operations over stdio. Its tools accept inline schema, query, and witness
data. They provide no path arguments and register no filesystem resources.

The [generated SQL workflow](docs/ai-sql-validation.md) reads local
artifacts and applies SQL admission inside the same disposable workers.
It confirms counterexamples in a separate worker before export.

CI checks resolved Python dependencies in separate environments for the
base install, build/test, the PostgreSQL extra, and the notebook extra.
[Release verification](docs/release-provenance.md) explains how to check the
published wheel and what that check does not establish.

Report security issues privately to the maintainers using the repository's
private vulnerability reporting feature if available, or through an existing
private maintainer contact. Include a synthetic reproduction and affected
versions. Omit credentials and production data. Confirm a private reporting
channel before public release.
