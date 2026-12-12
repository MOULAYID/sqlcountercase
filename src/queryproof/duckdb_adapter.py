"""Disposable DuckDB files for admitted QueryProof SELECTs."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from ._values import Row, is_int64
from .fixtures import _snapshot_fixture, validate_fixture
from .schema import Schema, _tables_in_load_order
from .select import BoundSelect, UnsupportedSelect, admit_select


class DuckDBExecutionError(RuntimeError):
    """The DuckDB adapter could not complete the request."""


class DuckDBLimitExceeded(DuckDBExecutionError):
    """A DuckDB execution budget was exceeded."""

    def __init__(self, limit: str) -> None:
        self.limit = limit
        super().__init__(f"DuckDB limit exceeded: {limit}")


@dataclass(frozen=True, slots=True)
class DuckDBLimits:
    """Fixture, result, and DuckDB-managed memory budgets."""

    max_fixture_rows: int = 10_000
    max_fixture_cells: int = 100_000
    max_result_rows: int = 10_000
    max_result_cells: int = 100_000
    memory_limit_mib: int = 128

    def __post_init__(self) -> None:
        for field in (
            "max_fixture_rows", "max_fixture_cells", "max_result_rows", "max_result_cells",
            "memory_limit_mib",
        ):
            value = getattr(self, field)
            minimum = 1 if field == "memory_limit_mib" else 0
            if type(value) is not int or not minimum <= value <= 2**31 - 1:
                raise ValueError(f"{field} must be an integer from {minimum} to 2147483647")


@dataclass(frozen=True, slots=True)
class DuckDBResult:
    """A complete positional observation and its DuckDB runtime version."""

    engine_version: str
    arity: int
    rows: tuple[Row, ...]


def execute_duckdb(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    sql: str,
    *,
    limits: DuckDBLimits = DuckDBLimits(),
) -> DuckDBResult:
    """Load a fresh file, then execute one admitted SELECT read-only."""
    if type(limits) is not DuckDBLimits:
        raise ValueError("limits must be a DuckDBLimits declaration")
    if type(schema) is not Schema:
        raise ValueError("DuckDB execution requires a Schema declaration")
    query = admit_select(sql, schema)
    if sum(len(table.columns) for table in schema.tables) > 512:
        raise DuckDBLimitExceeded("max_schema_columns")
    snapshot = _snapshot_fixture(
        schema, fixture, limits.max_fixture_rows, limits.max_fixture_cells, DuckDBLimitExceeded
    )
    validate_fixture(schema, snapshot)

    try:
        import duckdb
    except ImportError as error:
        raise DuckDBExecutionError("Install queryproof[duckdb] to use DuckDB") from error

    config = {
        "enable_external_access": False,
        "allow_persistent_secrets": False,
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
        "python_enable_replacements": False,
        "threads": 1,
        "memory_limit": f"{limits.memory_limit_mib}MiB",
        "max_temp_directory_size": "0B",
    }
    try:
        with TemporaryDirectory(prefix="queryproof-duckdb-") as directory:
            path = str(Path(directory) / "fixture.duckdb")
            with duckdb.connect(path, config=config) as connection:
                _validate_identifiers(connection, query)
                _load_fixture(connection, schema, snapshot)
            with duckdb.connect(path, read_only=True, config=config) as connection:
                connection.execute("SET lock_configuration = true")
                return _read_result(connection, query, limits, duckdb.__version__)
    except duckdb.OutOfMemoryException as error:
        raise DuckDBLimitExceeded("memory_limit_mib") from error
    except (duckdb.Error, OSError) as error:
        raise DuckDBExecutionError("DuckDB could not complete the request") from error


def _validate_identifiers(connection, query: BoundSelect) -> None:
    used = {source.name.lower() for source in query.sources}
    used.update(source.table.name.lower() for source in query.sources)
    used.update(binding.column.name.lower() for binding in query.columns)
    reserved = connection.execute(
        "SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category = 'reserved'"
    ).fetchall()
    if used.intersection(word for word, in reserved):
        raise UnsupportedSelect("identifier conflicts with a DuckDB keyword")


def _quote(name: str) -> str:
    # Schema identifiers contain only ASCII letters, digits, and underscores.
    return f'"{name}"'


def _load_fixture(connection, schema: Schema, fixture: dict[str, tuple[Row, ...]]) -> None:
    tables = {table.name.lower(): table for table in schema.tables}
    for table in _tables_in_load_order(schema):
        definitions = [
            f"{_quote(column.name)} BIGINT" + ("" if column.nullable else " NOT NULL")
            for column in table.columns
        ]
        if table.primary_key is not None:
            definitions.append(f"PRIMARY KEY ({_quote(table.primary_key)})")
        for key in table.foreign_keys:
            parent = tables[key.references_table.lower()]
            assert parent.primary_key is not None
            definitions.append(
                f"FOREIGN KEY ({_quote(key.column)}) "
                f"REFERENCES {_quote(parent.name)} ({_quote(parent.primary_key)})"
            )
        relation = _quote(table.name)
        connection.execute(f"CREATE TABLE {relation} ({', '.join(definitions)})")
        if fixture[table.name]:
            placeholders = ", ".join("?" for _ in table.columns)
            connection.executemany(f"INSERT INTO {relation} VALUES ({placeholders})", fixture[table.name])


def _read_result(connection, query: BoundSelect, limits: DuckDBLimits, version: str) -> DuckDBResult:
    cap = min(limits.max_result_rows, limits.max_result_cells // query.arity)
    statement = query.sql.rstrip().removesuffix(";")
    cursor = connection.execute(f"SELECT * FROM ({statement}) AS queryproof_result LIMIT ?", (cap + 1,))
    if cursor.description is None or len(cursor.description) != query.arity:
        raise DuckDBExecutionError("DuckDB result arity differs from the admitted SELECT")
    rows = cursor.fetchall()
    if len(rows) > limits.max_result_rows:
        raise DuckDBLimitExceeded("max_result_rows")
    if len(rows) * query.arity > limits.max_result_cells:
        raise DuckDBLimitExceeded("max_result_cells")
    if any(cell is not None and not is_int64(cell) for row in rows for cell in row):
        raise DuckDBExecutionError("DuckDB returned a value outside the integer and NULL domain")
    return DuckDBResult(version, query.arity, tuple(rows))
