# Disposable SQLite execution

`execute_sqlite(schema, fixture, sql, limits=SQLiteLimits())` admits one
MVP SELECT, snapshots and validates its fixture, and opens a fresh
`:memory:` connection. The adapter creates tables parent-first, quotes
schema identifiers, and binds every fixture cell. It enables foreign key
enforcement before loading and uses `WITHOUT ROWID` for keyed tables.

After loading, the adapter switches the connection to SQLite query-only
mode. A separate default-deny authorizer allows SELECT, reads of declared
columns on the admitted main-database tables, and `COUNT`. It also permits
the table-level read SQLite reports for constant projections and
`COUNT(*)`. The connection uses in-memory temporary storage, disables
attached databases and trusted schema mode, and closes on success or
failure. [SQLite authorizer](https://sqlite.org/c3ref/set_authorizer.html) ·
[SQLite pragmas](https://sqlite.org/pragma.html)

The immutable `SQLiteResult` contains `engine_version`, `arity` and
`rows`. Arity comes from SQLite even when no rows are returned. The adapter
checks it against the admission result and validates every returned cell.
The row sequence preserves SQLite's returned order and multiplicities.
Use `same_bag` when comparing unordered results. A limit failure returns
no partial observation.

## Limits

| `SQLiteLimits` field | Default | Scope |
|---|---:|---|
| `max_schema_columns` | 512 | Total declared columns across all tables |
| `max_schema_name_chars` | 65,536 | Total identifier characters in declarations and key references |
| `max_fixture_rows` | 10,000 | Total fixture rows across all tables |
| `max_fixture_cells` | 100,000 | Total fixture cells across all tables |
| `max_result_rows` | 10,000 | Rows in the completed observation |
| `max_result_cells` | 100,000 | Cells in the completed observation |
| `max_database_pages` | 4,096 | Main database pages of 4,096 bytes each, or 16 MiB by default |
| `max_vm_steps` | 1,000,000 | Approximate SQLite instruction budget measured through progress callbacks |
| `timeout_seconds` | 2 | Cooperative wall-clock budget for the call |

SELECT admission also applies its own SQL length and nesting limits.
The adapter checks the deadline before opening SQLite, during progress
callbacks, and before returning. Progress callbacks run at intervals of
up to 100 virtual-machine instructions. The instruction budget is
approximate and both execution limits depend on SQLite reaching a
progress callback. The page budget bounds the main database. Temporary
query memory and total process memory are outside that budget.
[SQLite progress callbacks](https://sqlite.org/c3ref/progress_handler.html)

`SQLiteLimitExceeded` is a `SQLiteExecutionError` with a `limit`
attribute naming the exhausted setting. Other SQLite setup, execution, or
observation errors raise `SQLiteExecutionError`. Invalid fixtures raise
`ValueError`, and SQL outside the MVP fragment raises `UnsupportedSelect`.

The adapter runs in the caller's process. Hosted replay still requires
separate worker isolation and OS-enforced CPU and memory budgets.
