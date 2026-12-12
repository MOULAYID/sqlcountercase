# DuckDB execution adapter

Install the optional DuckDB dependency from the repository root.

```sh
python -m pip install ".[duckdb]"
```

```python
from queryproof import Column, Schema, Table, execute_duckdb, execute_sqlite, same_bag

schema = Schema((Table("samples", (Column("value", nullable=True),)),))
fixture = {"samples": [(9,), (9,), (None,)]}
sql = "SELECT COUNT(*), COUNT(value) FROM samples"
duckdb = execute_duckdb(schema, fixture, sql)
sqlite = execute_sqlite(schema, fixture, sql)
assert same_bag(duckdb.rows, sqlite.rows, left_arity=duckdb.arity, right_arity=sqlite.arity)
```

The adapter admits the SELECT and validates the bounded fixture before
creating a fresh database file in a temporary directory. It loads
the fixture into `BIGINT` columns with the declared nullability and
keys, closes the writer, and reopens the file with DuckDB's
`read_only=True` connection option. Both connections disable external
access, extension auto-install and autoload, persistent secrets, and
Python replacement scans. The query connection locks its configuration,
and the temporary directory is removed when the call exits.
[DuckDB read-only connections](https://duckdb.org/docs/clients/python/dbapi)
· [DuckDB security settings](https://duckdb.org/docs/1.4/operations_manual/securing_duckdb/overview)

Results carry the DuckDB version, positional arity, and rows of signed
64-bit Python integers or `None`. Compare rows as bags. DuckDB reserved
identifiers can further restrict the shared SELECT fragment. The
comparison runner, CLI, and v1 witness replay use SQLite.

`DuckDBLimits` sets fixture and result row and cell budgets and a
DuckDB-managed memory limit. The adapter caps schemas at 512 columns,
uses one DuckDB thread, and disables temporary spill. Exceeding a
result budget raises `DuckDBLimitExceeded` without returning partial
rows. The memory setting limits DuckDB-managed memory and does not
provide a process memory cap or a wall-clock deadline. Use synthetic
data in a trusted process.

## Run parity tests

Use the disposable database described in the
[PostgreSQL adapter guide](postgres.md) and set `QUERYPROOF_POSTGRES_DSN`
to include the live PostgreSQL leg.

```sh
python -m pip install ".[test,duckdb,postgres]"
python -m pytest -q tests/test_duckdb_adapter.py tests/test_postgres_adapter.py
```

DuckDB and PostgreSQL are checked independently against the same
SQLite observations and hand-expected bags. Cases cover NULL,
duplicate rows, DISTINCT, COUNT, signed integer boundaries, inner and
left joins, an empty result, and repeated projection columns. The
DuckDB safety tests also verify that writes and external file reads
fail in the query phase and that files are removed after success and
failure.

D27 verification passed all 565 tests on both DuckDB 1.4.3 and 1.5.6,
with SQLite 3.50.4, PostgreSQL 16.15, and Psycopg 3.3.10. The PostgreSQL
leg ran with a restricted login on a disposable server.
