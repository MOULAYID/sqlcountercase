# PostgreSQL execution adapter

Install the optional driver and use a disposable PostgreSQL test database
with a dedicated role that can connect and create temporary tables.
Supply a trusted connection string through `QUERYPROOF_POSTGRES_DSN`.

```sh
python -m pip install ".[postgres]"
```

```python
import os

from queryproof import Column, Schema, Table, execute_postgres, execute_sqlite, same_bag

schema = Schema((Table("observations", (Column("value", nullable=True),)),))
fixture = {"observations": [(1,), (1,), (None,)]}
sql = "SELECT COUNT(*), COUNT(value) FROM observations"
postgres = execute_postgres(schema, fixture, sql, dsn=os.environ["QUERYPROOF_POSTGRES_DSN"])
sqlite = execute_sqlite(schema, fixture, sql)
assert same_bag(postgres.rows, sqlite.rows, left_arity=postgres.arity, right_arity=sqlite.arity)
```

The adapter admits SQL and validates the bounded fixture before connecting.
It loads signed 64-bit integers into temporary `bigint` tables with the
declared nullability and keys. Each call opens a fresh session. The fixture
load uses a write transaction, then the adapter verifies that the SELECT
transaction is read-only. Relation lookup is limited to the session's
temporary schema and PostgreSQL's system catalog. SQL admission also
prevents writes to temporary tables, which PostgreSQL permits in a
read-only transaction. Closing the session drops the fixture tables.
[PostgreSQL transaction modes](https://www.postgresql.org/docs/16/sql-set-transaction.html)
· [PostgreSQL search path and statement timeout](https://www.postgresql.org/docs/16/runtime-config-client.html)

`PostgreSQLLimits` sets the connection timeout, per-statement server timeout,
fixture row and cell budgets, and result row and cell budgets. The adapter
also limits the schema to 512 columns. A result over budget raises
`PostgreSQLLimitExceeded` rather than returning a partial observation.
These settings do not cap total server CPU, memory, or elapsed time
across the entire load. Use a disposable test database and synthetic data.

The result includes the server version, positional arity, and rows of
Python integers and `None`. Compare rows as bags. PostgreSQL-specific
keywords, system column names, and identifiers longer than the server's
limit can restrict the shared SELECT fragment. The comparison runner,
CLI, and v1 witness replay still use SQLite.

## Run parity tests

Set `QUERYPROOF_POSTGRES_DSN` to a disposable server, then run:

```sh
python -m pip install ".[test,postgres]"
python -m pytest -q tests/test_postgres_adapter.py
```

The live tests are skipped when the DSN is absent. They check duplicate
multiplicity, NULL and COUNT semantics, signed integer boundaries,
inner and left joins, and empty results. They also check session cleanup,
read-only enforcement, server timeout, and resource limits.

D26 verification ran the full suite with PostgreSQL 16.15, Psycopg 3.3.10,
and SQLite 3.50.4. All 546 tests passed with a restricted PostgreSQL login
role granted database connect and temporary-table privileges. The test
server used `postgres:16-alpine` at digest
`sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea`.
