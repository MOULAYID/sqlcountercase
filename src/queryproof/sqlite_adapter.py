"""Disposable, read-only SQLite execution for one admitted SELECT."""

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from time import monotonic

from ._values import Row, is_int64
from .fixtures import _snapshot_fixture, validate_fixture
from .schema import Schema, _tables_in_load_order
from .select import BoundSelect, admit_select

_PAGE_SIZE = 4096
_PROGRESS_INTERVAL = 100


class SQLiteExecutionError(RuntimeError):
    """The SQLite adapter could not complete a valid execution request."""


class SQLiteLimitExceeded(SQLiteExecutionError):
    """Execution was stopped by a configured resource limit."""

    def __init__(self, limit: str) -> None:
        self.limit = limit
        super().__init__(f"SQLite limit exceeded: {limit}")


@dataclass(frozen=True, slots=True)
class SQLiteLimits:
    """Input, output, database page, and execution budgets for one call."""

    max_schema_columns: int = 512
    max_schema_name_chars: int = 65_536
    max_fixture_rows: int = 10_000
    max_fixture_cells: int = 100_000
    max_result_rows: int = 10_000
    max_result_cells: int = 100_000
    max_database_pages: int = 4096
    max_vm_steps: int = 1_000_000
    timeout_seconds: float = 2.0

    def __post_init__(self) -> None:
        for name in (
            "max_schema_columns", "max_schema_name_chars", "max_fixture_rows", "max_fixture_cells",
            "max_result_rows", "max_result_cells", "max_database_pages", "max_vm_steps",
        ):
            value = getattr(self, name)
            minimum = 0 if name.startswith(("max_fixture_", "max_result_")) else 1
            if type(value) is not int or not minimum <= value <= 2**31 - 1:
                raise ValueError(f"{name} must be an integer from {minimum} to 2147483647")
        _validate_timeout(self.timeout_seconds)


def _validate_timeout(seconds: float) -> None:
    try:
        timeout = float(seconds) if type(seconds) in (int, float) else 0
    except OverflowError as error:
        raise ValueError("timeout_seconds must be finite and positive") from error
    if not 0 < timeout < float("inf"):
        raise ValueError("timeout_seconds must be finite and positive")


@dataclass(frozen=True, slots=True)
class SQLiteResult:
    """A complete positional observation and its SQLite runtime version."""

    engine_version: str
    arity: int
    rows: tuple[Row, ...]


def execute_sqlite(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    sql: str,
    *,
    limits: SQLiteLimits = SQLiteLimits(),
) -> SQLiteResult:
    """Validate, load and run one SELECT on a new in-memory connection."""
    deadline = _start_execution(schema, limits)
    query = admit_select(sql, schema)
    snapshot = _validated_snapshot(schema, fixture, limits)
    (result,) = _execute_admitted(schema, snapshot, (query,), limits, deadline)
    return result


def _start_execution(schema: Schema, limits: SQLiteLimits) -> float:
    started = monotonic()
    _validate_execution_inputs(schema, limits)
    return started + limits.timeout_seconds


def _new_deadline(timeout_seconds: float) -> float:
    return monotonic() + timeout_seconds


def _validate_execution_inputs(schema: Schema, limits: SQLiteLimits) -> None:
    if type(limits) is not SQLiteLimits:
        raise ValueError("limits must be a SQLiteLimits declaration")
    if type(schema) is not Schema:
        raise ValueError("SQLite execution requires a Schema declaration")
    if (
        len(schema.tables) > limits.max_schema_columns
        or sum(len(table.columns) for table in schema.tables) > limits.max_schema_columns
    ):
        raise SQLiteLimitExceeded("max_schema_columns")
    name_chars = sum(
        len(table.name)
        + sum(len(column.name) for column in table.columns)
        + len(table.primary_key or "")
        + sum(len(key.column) + len(key.references_table) for key in table.foreign_keys)
        for table in schema.tables
    )
    if name_chars > limits.max_schema_name_chars:
        raise SQLiteLimitExceeded("max_schema_name_chars")


def _validated_snapshot(
    schema: Schema, fixture: Mapping[str, list[Row] | tuple[Row, ...]], limits: SQLiteLimits
) -> dict[str, tuple[Row, ...]]:
    snapshot = _snapshot_fixture(
        schema, fixture, limits.max_fixture_rows, limits.max_fixture_cells, SQLiteLimitExceeded
    )
    validate_fixture(schema, snapshot)
    return snapshot


def _check_deadline(deadline: float, limit: str = "timeout_seconds") -> None:
    if monotonic() >= deadline:
        raise SQLiteLimitExceeded(limit)


def _execute_admitted(
    schema: Schema,
    snapshot: dict[str, tuple[Row, ...]],
    queries: tuple[BoundSelect, ...],
    limits: SQLiteLimits,
    deadline: float,
) -> tuple[SQLiteResult, ...]:
    _check_deadline(deadline)

    interval = min(_PROGRESS_INTERVAL, limits.max_vm_steps)
    remaining = limits.max_vm_steps
    interrupted: str | None = None

    def progress() -> int:
        nonlocal remaining, interrupted
        remaining -= interval
        if monotonic() >= deadline:
            interrupted = "timeout_seconds"
        elif remaining <= 0:
            interrupted = "max_vm_steps"
        return int(interrupted is not None)

    try:
        with closing(sqlite3.connect(":memory:", cached_statements=0)) as connection:
            _configure(connection, limits)
            connection.set_progress_handler(progress, interval)
            _load_fixture(connection, schema, snapshot)
            _lock_query_phase(connection, queries[0])
            results = [_read_result(connection, queries[0], limits)]
            for query in queries[1:]:
                _check_deadline(deadline)
                connection.set_authorizer(_query_authorizer(query))
                results.append(_read_result(connection, query, limits))
    except sqlite3.Error as error:
        if interrupted is not None:
            raise SQLiteLimitExceeded(interrupted) from error
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            raise SQLiteLimitExceeded("max_database_pages") from error
        raise SQLiteExecutionError("SQLite could not complete the request") from error
    _check_deadline(deadline)
    return tuple(results)


def _configure(connection: sqlite3.Connection, limits: SQLiteLimits) -> None:
    connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    for setting, value in (
        ("foreign_keys", 1), ("trusted_schema", 0), ("temp_store", 2), ("page_size", _PAGE_SIZE)
    ):
        connection.execute(f"PRAGMA {setting} = {value}")
        if connection.execute(f"PRAGMA {setting}").fetchone() != (value,):
            raise SQLiteExecutionError(f"SQLite could not enable required setting {setting}")
    pages = connection.execute(f"PRAGMA main.max_page_count = {limits.max_database_pages}").fetchone()
    if pages is None or not 0 < pages[0] <= limits.max_database_pages:
        raise SQLiteExecutionError("SQLite could not enforce the database page limit")


def _quote(name: str) -> str:
    # Schema validation restricts these names to ASCII identifier characters.
    return f'"{name}"'


def _load_fixture(
    connection: sqlite3.Connection, schema: Schema, fixture: dict[str, tuple[Row, ...]]
) -> None:
    tables = {table.name.lower(): table for table in schema.tables}
    for table in _tables_in_load_order(schema):
        definitions = [
            f"{_quote(column.name)} INTEGER" + ("" if column.nullable else " NOT NULL")
            for column in table.columns
        ]
        if table.primary_key is not None:
            definitions.append(f"PRIMARY KEY ({_quote(table.primary_key)})")
        for key in table.foreign_keys:
            parent = tables[key.references_table.lower()]
            assert parent.primary_key is not None  # The schema resolves parent keys.
            definitions.append(
                f"FOREIGN KEY ({_quote(key.column)}) "
                f"REFERENCES {_quote(parent.name)} ({_quote(parent.primary_key)})"
            )
        suffix = " WITHOUT ROWID" if table.primary_key is not None else ""
        connection.execute(f"CREATE TABLE {_quote(table.name)} ({', '.join(definitions)}){suffix}")
        placeholders = ", ".join("?" for _ in table.columns)
        connection.executemany(
            f"INSERT INTO {_quote(table.name)} VALUES ({placeholders})", fixture[table.name]
        )
    connection.commit()


def _lock_query_phase(connection: sqlite3.Connection, query: BoundSelect) -> None:
    connection.execute("PRAGMA query_only = ON")
    if connection.execute("PRAGMA query_only").fetchone() != (1,):
        raise SQLiteExecutionError("SQLite could not enable read-only query mode")
    connection.set_authorizer(_query_authorizer(query))


def _query_authorizer(
    query: BoundSelect,
) -> Callable[[int, str | None, str | None, str | None, str | None], int]:
    tables = {
        source.table.name.lower(): {column.name.lower() for column in source.table.columns}
        for source in query.sources
    }

    def authorize(
        action: int, first: str | None, second: str | None, database: str | None, source: str | None
    ) -> int:
        if source is not None:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and second is not None and second.lower() == "count":
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and first is not None:
            columns = tables.get(first.lower())
            if columns is not None and second is not None:
                # With COUNT(*) or a constant projection the table read can
                # have an empty column name and no reported database name.
                if second == "" and database in {None, "main"}:
                    return sqlite3.SQLITE_OK
                if database == "main" and second.lower() in columns:
                    return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return authorize


def _read_result(
    connection: sqlite3.Connection, query: BoundSelect, limits: SQLiteLimits
) -> SQLiteResult:
    cursor = connection.execute(query.sql)
    if cursor.description is None or len(cursor.description) != query.arity:
        raise SQLiteExecutionError("SQLite result arity differs from the admitted SELECT")

    rows: list[Row] = []
    for row in cursor:
        if len(rows) >= limits.max_result_rows:
            raise SQLiteLimitExceeded("max_result_rows")
        if (len(rows) + 1) * query.arity > limits.max_result_cells:
            raise SQLiteLimitExceeded("max_result_cells")
        if any(cell is not None and not is_int64(cell) for cell in row):
            raise SQLiteExecutionError("SQLite returned a value outside the integer and NULL domain")
        rows.append(row)
    return SQLiteResult(sqlite3.sqlite_version, query.arity, tuple(rows))
