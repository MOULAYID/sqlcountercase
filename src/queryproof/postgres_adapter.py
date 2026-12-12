"""Disposable PostgreSQL sessions for admitted QueryProof SELECTs."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ._values import Row, is_int64
from .fixtures import _snapshot_fixture, validate_fixture
from .schema import Schema, _tables_in_load_order
from .select import BoundSelect, UnsupportedSelect, admit_select


class PostgreSQLExecutionError(RuntimeError):
    """The PostgreSQL adapter could not complete the request."""


class PostgreSQLLimitExceeded(PostgreSQLExecutionError):
    """A PostgreSQL execution budget was exceeded."""

    def __init__(self, limit: str) -> None:
        self.limit = limit
        super().__init__(f"PostgreSQL limit exceeded: {limit}")


@dataclass(frozen=True, slots=True)
class PostgreSQLLimits:
    """Connection, statement, fixture, and result budgets."""

    connect_timeout_seconds: int = 5
    statement_timeout_ms: int = 2000
    max_fixture_rows: int = 10_000
    max_fixture_cells: int = 100_000
    max_result_rows: int = 10_000
    max_result_cells: int = 100_000

    def __post_init__(self) -> None:
        for field in (
            "connect_timeout_seconds", "statement_timeout_ms", "max_fixture_rows",
            "max_fixture_cells", "max_result_rows", "max_result_cells",
        ):
            value = getattr(self, field)
            minimum = 1 if field.endswith(("_seconds", "_ms")) else 0
            if type(value) is not int or not minimum <= value <= 2**31 - 1:
                raise ValueError(f"{field} must be an integer from {minimum} to 2147483647")


@dataclass(frozen=True, slots=True)
class PostgreSQLResult:
    """A complete positional observation and its PostgreSQL server version."""

    engine_version: str
    arity: int
    rows: tuple[Row, ...]


def execute_postgres(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    sql: str,
    *,
    dsn: str,
    limits: PostgreSQLLimits = PostgreSQLLimits(),
) -> PostgreSQLResult:
    """Run one admitted SELECT in an isolated session on a trusted test server."""
    if type(limits) is not PostgreSQLLimits:
        raise ValueError("limits must be a PostgreSQLLimits declaration")
    if type(schema) is not Schema:
        raise ValueError("PostgreSQL execution requires a Schema declaration")
    if type(dsn) is not str or not dsn.strip():
        raise ValueError("PostgreSQL execution requires a nonempty DSN")

    query = admit_select(sql, schema)
    if sum(len(table.columns) for table in schema.tables) > 512:
        raise PostgreSQLLimitExceeded("max_schema_columns")
    snapshot = _snapshot_fixture(
        schema, fixture, limits.max_fixture_rows, limits.max_fixture_cells, PostgreSQLLimitExceeded
    )
    validate_fixture(schema, snapshot)

    try:
        import psycopg
    except ImportError as error:
        raise PostgreSQLExecutionError("Install queryproof[postgres] to use PostgreSQL") from error

    try:
        with psycopg.connect(dsn, connect_timeout=limits.connect_timeout_seconds) as connection:
            connection.execute("SET TRANSACTION READ WRITE")
            connection.execute("SET search_path = pg_temp, pg_catalog")
            connection.execute("SELECT set_config('statement_timeout', %s, false)",
                               (str(limits.statement_timeout_ms),))
            _validate_identifiers(connection, schema, query)
            _load_fixture(connection, schema, snapshot)
            connection.commit()

            connection.execute("SET TRANSACTION READ ONLY")
            if connection.execute("SHOW transaction_read_only").fetchone() != ("on",):
                raise PostgreSQLExecutionError("PostgreSQL did not enable read-only mode")
            version, = connection.execute("SHOW server_version").fetchone()
            return _read_result(connection, query, limits, version)
    except psycopg.errors.QueryCanceled as error:
        # A server administrator can also cancel a statement.
        if error.diag.message_primary == "canceling statement due to statement timeout":
            raise PostgreSQLLimitExceeded("statement_timeout_ms") from error
        raise PostgreSQLExecutionError("PostgreSQL canceled execution") from error
    except psycopg.Error as error:
        suffix = f" (SQLSTATE {error.sqlstate})" if error.sqlstate else ""
        raise PostgreSQLExecutionError(f"PostgreSQL could not complete the request{suffix}") from error


def _validate_identifiers(connection, schema: Schema, query: BoundSelect) -> None:
    # PostgreSQL truncates long unquoted names and treats some of SQLite's
    # legal identifiers as expressions or syntax.
    max_length, = connection.execute("SHOW max_identifier_length").fetchone()
    declared = {table.name.lower() for table in schema.tables}
    columns = {column.name.lower() for table in schema.tables for column in table.columns}
    if columns.intersection({"tableoid", "xmin", "cmin", "xmax", "cmax", "ctid"}):
        raise UnsupportedSelect("schema column conflicts with a PostgreSQL system column")
    used = {source.name.lower() for source in query.sources}
    used.update(source.table.name.lower() for source in query.sources)
    used.update(binding.column.name.lower() for binding in query.columns)
    if any(len(name) > int(max_length) for name in declared | columns | used):
        raise UnsupportedSelect("identifier exceeds PostgreSQL's identifier length limit")
    keywords = connection.execute(
        "SELECT word FROM pg_catalog.pg_get_keywords() WHERE catcode <> 'U'"
    )
    if used.intersection(word for word, in keywords):
        raise UnsupportedSelect("identifier conflicts with a PostgreSQL keyword")


def _quote(name: str) -> str:
    # The schema permits only ASCII identifier characters.
    return f'"{name.lower()}"'


def _load_fixture(connection, schema: Schema, fixture: dict[str, tuple[Row, ...]]) -> None:
    tables = {table.name.lower(): table for table in schema.tables}
    # Reserve every fixture relation name before PostgreSQL names key indexes.
    for table in schema.tables:
        definitions = [
            f"{_quote(column.name)} bigint" + ("" if column.nullable else " NOT NULL")
            for column in table.columns
        ]
        relation = f"pg_temp.{_quote(table.name)}"
        connection.execute(f"CREATE TEMP TABLE {relation} ({', '.join(definitions)})")
    for table in _tables_in_load_order(schema):
        relation = f"pg_temp.{_quote(table.name)}"
        if table.primary_key is not None:
            connection.execute(f"ALTER TABLE {relation} ADD PRIMARY KEY ({_quote(table.primary_key)})")
        for key in table.foreign_keys:
            parent = tables[key.references_table.lower()]
            assert parent.primary_key is not None
            connection.execute(
                f"ALTER TABLE {relation} ADD FOREIGN KEY ({_quote(key.column)}) "
                f"REFERENCES pg_temp.{_quote(parent.name)} ({_quote(parent.primary_key)})"
            )
        if fixture[table.name]:
            placeholders = ", ".join("%s" for _ in table.columns)
            with connection.cursor() as cursor:
                cursor.executemany(f"INSERT INTO {relation} VALUES ({placeholders})", fixture[table.name])


def _read_result(connection, query: BoundSelect, limits: PostgreSQLLimits, version: str) -> PostgreSQLResult:
    cap = min(limits.max_result_rows, limits.max_result_cells // query.arity)
    statement = query.sql.rstrip().removesuffix(";")
    cursor = connection.execute(f"SELECT * FROM ({statement}) AS queryproof_result LIMIT %s", (cap + 1,))
    if cursor.description is None or len(cursor.description) != query.arity:
        raise PostgreSQLExecutionError("PostgreSQL result arity differs from the admitted SELECT")
    rows = cursor.fetchall()
    if len(rows) > limits.max_result_rows:
        raise PostgreSQLLimitExceeded("max_result_rows")
    if len(rows) * query.arity > limits.max_result_cells:
        raise PostgreSQLLimitExceeded("max_result_cells")
    return PostgreSQLResult(version, query.arity, tuple(tuple(map(_integer_cell, row)) for row in rows))


def _integer_cell(value: object) -> int | None:
    if value is None or is_int64(value):
        return value
    # PostgreSQL parses the signed minimum literal as unary minus on numeric.
    if isinstance(value, Decimal) and -(2**63) <= value < 2**63:
        integer = int(value)
        if integer == value:
            return integer
    raise PostgreSQLExecutionError("PostgreSQL returned a value outside the integer and NULL domain")
