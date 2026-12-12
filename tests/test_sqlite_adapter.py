import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from queryproof import (
    Column,
    ForeignKey,
    Schema,
    SQLiteExecutionError,
    SQLiteLimitExceeded,
    SQLiteLimits,
    Table,
    UnsupportedSelect,
    admit_select,
    execute_sqlite,
)
from queryproof import sqlite_adapter


@pytest.fixture
def schema():
    return Schema((Table("observations", (Column("value", nullable=True),)),))


def test_counts_preserve_null_semantics_and_engine_metadata(schema):
    result = execute_sqlite(
        schema, {"observations": [(None,), (1,), (1,)]},
        "SELECT COUNT(*), COUNT(value) FROM observations",
    )
    assert result.engine_version == sqlite3.sqlite_version
    assert result.arity == 2
    assert result.rows == ((3, 2),)


def test_duplicate_rows_integer_bounds_and_empty_arity(schema):
    fixture = {"observations": [(None,), (None,), (-(2**63),), (2**63 - 1,)]}
    result = execute_sqlite(schema, fixture, "SELECT value FROM observations")
    assert Counter(result.rows) == Counter(fixture["observations"])
    empty = execute_sqlite(schema, {"observations": []}, "SELECT value, NULL FROM observations")
    assert empty.arity == 2
    assert empty.rows == ()


def test_parent_first_loading_with_declared_name_quoting():
    parent = Table(
        "Parent", (Column("select", nullable=True), Column("Id", nullable=False)), primary_key="ID"
    )
    child = Table(
        "Child", (Column("id", nullable=False), Column("parent_id", nullable=True)),
        primary_key="id", foreign_keys=(ForeignKey("PARENT_ID", "PARENT"),),
    )
    result = execute_sqlite(
        Schema((child, parent)),
        {"Child": [(10, 1), (11, None)], "Parent": [(None, 1), (None, 2)]},
        "SELECT p.id, c.id FROM parent AS p LEFT JOIN child AS c ON p.id = c.parent_id",
    )
    assert Counter(result.rows) == Counter([(1, 10), (2, None)])


def test_adapter_uses_independent_fixture_snapshot(schema, monkeypatch):
    rows = [(1,)]
    validate = sqlite_adapter.validate_fixture

    def validate_then_mutate(declaration, snapshot):
        validate(declaration, snapshot)
        rows.append((2,))

    monkeypatch.setattr(sqlite_adapter, "validate_fixture", validate_then_mutate)
    result = execute_sqlite(schema, {"observations": rows}, "SELECT value FROM observations")
    assert result.rows == ((1,),)


@pytest.mark.parametrize(
    "sql", ["DELETE FROM observations", "SELECT value FROM observations; SELECT 1",
            "SELECT rowid FROM observations", "SELECT random() FROM observations"],
)
def test_unsupported_sql_rejected_before_connection(schema, monkeypatch, sql):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("unsupported queries must be rejected before connecting")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unexpected_connection)
    with pytest.raises(UnsupportedSelect):
        execute_sqlite(schema, {"observations": []}, sql)


def test_invalid_fixture_rejected_before_connection(schema, monkeypatch):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("invalid fixtures must be rejected before connecting")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unexpected_connection)
    with pytest.raises(ValueError, match="signed 64-bit"):
        execute_sqlite(schema, {"observations": [(True,)]}, "SELECT value FROM observations")


@pytest.mark.parametrize(
    "sql", ["INSERT INTO observations VALUES (3)", "PRAGMA query_only",
            "SELECT rowid FROM observations", "SELECT name FROM sqlite_schema",
            "SELECT abs(value) FROM observations", "SELECT value FROM other"],
)
def test_engine_authorizer_enforces_query_phase_independently(schema, sql):
    admitted = admit_select("SELECT COUNT(*) FROM observations", schema)
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(
            "CREATE TABLE observations (value INTEGER); CREATE TABLE other (value INTEGER);"
        )
        sqlite_adapter._lock_query_phase(connection, admitted)
        with pytest.raises(sqlite3.DatabaseError, match="authoriz|prohibited"):
            connection.execute(sql)
        assert connection.execute("SELECT COUNT(*) FROM observations").fetchall() == [(0,)]


def test_query_only_blocks_writes_independently_of_authorizer(schema):
    admitted = admit_select("SELECT value FROM observations", schema)
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations (value INTEGER)")
        sqlite_adapter._lock_query_phase(connection, admitted)
        connection.set_authorizer(None)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("INSERT INTO observations VALUES (1)")


@pytest.mark.parametrize(
    ("limit", "setting"),
    [
        ("max_schema_name_chars", 1),
        ("max_fixture_rows", 1),
        ("max_fixture_cells", 1),
        ("max_result_rows", 1),
        ("max_result_cells", 1),
        ("max_database_pages", 1),
    ],
)
def test_resource_limit_failures_are_reported(schema, limit, setting):
    with pytest.raises(SQLiteLimitExceeded) as error:
        execute_sqlite(
            schema, {"observations": [(1,), (2,)]}, "SELECT value FROM observations",
            limits=SQLiteLimits(**{limit: setting}),
        )
    assert error.value.limit == limit


def test_schema_column_limit_counts_all_tables(schema):
    second = Table("other", (Column("value", nullable=True),))
    with pytest.raises(SQLiteLimitExceeded, match="max_schema_columns"):
        execute_sqlite(
            Schema((*schema.tables, second)), {"observations": [], "other": []},
            "SELECT value FROM observations", limits=SQLiteLimits(max_schema_columns=1),
        )


def test_row_and_cell_limits_accept_exact_budget_and_empty_results(schema):
    sql = "SELECT value, NULL FROM observations"
    result = execute_sqlite(
        schema, {"observations": [(1,)]}, sql,
        limits=SQLiteLimits(max_fixture_rows=1, max_fixture_cells=1, max_result_rows=1,
                            max_result_cells=2),
    )
    assert result.rows == ((1, None),)
    empty = execute_sqlite(
        schema, {"observations": []}, sql,
        limits=SQLiteLimits(max_fixture_rows=0, max_fixture_cells=0, max_result_rows=0,
                            max_result_cells=0),
    )
    assert empty.rows == ()


def test_vm_budget_interrupts_a_join_even_when_result_contains_one_row(schema):
    fixture = {"observations": [(1,)] * 100}
    limits = SQLiteLimits(max_vm_steps=5_000)
    scan = execute_sqlite(schema, fixture, "SELECT COUNT(*) FROM observations", limits=limits)
    assert scan.rows == ((100,),)
    with pytest.raises(SQLiteLimitExceeded, match="max_vm_steps"):
        execute_sqlite(
            schema, fixture,
            "SELECT COUNT(*) FROM observations AS a JOIN observations AS b ON a.value = b.value",
            limits=limits,
        )


@pytest.mark.parametrize("clock", [(0, 2), (0, 0, 2)], ids=["before-connection", "in-progress"])
def test_wall_timeout(schema, monkeypatch, clock):
    times = iter(clock)
    monkeypatch.setattr(sqlite_adapter, "monotonic", lambda: next(times, 2))
    with pytest.raises(SQLiteLimitExceeded, match="timeout_seconds"):
        execute_sqlite(
            schema, {"observations": [(1,)] * 100}, "SELECT COUNT(*) FROM observations",
            limits=SQLiteLimits(timeout_seconds=1),
        )


@pytest.mark.parametrize("max_rows", [1, 0], ids=["success", "failure"])
def test_connection_is_closed_on_success_and_limit_failure(schema, monkeypatch, max_rows):
    connect = sqlite3.connect
    opened = []

    def capture(*args, **kwargs):
        connection = connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", capture)
    limits = SQLiteLimits(max_result_rows=max_rows)
    if max_rows:
        execute_sqlite(schema, {"observations": [(1,)]}, "SELECT value FROM observations", limits=limits)
    else:
        with pytest.raises(SQLiteLimitExceeded):
            execute_sqlite(schema, {"observations": [(1,)]}, "SELECT value FROM observations",
                           limits=limits)
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")


@pytest.mark.parametrize(
    "args", [{"max_vm_steps": 0}, {"max_fixture_rows": -1}, {"max_result_rows": True},
             {"timeout_seconds": 0}, {"timeout_seconds": float("inf")}, {"timeout_seconds": True}],
)
def test_invalid_resource_settings_raise_value_error(args):
    with pytest.raises(ValueError):
        SQLiteLimits(**args)


def test_adapter_surfaces_native_failures_separately(schema, monkeypatch):
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("cannot open database")

    monkeypatch.setattr(sqlite_adapter.sqlite3, "connect", unavailable)
    with pytest.raises(SQLiteExecutionError, match="could not complete") as error:
        execute_sqlite(schema, {"observations": []}, "SELECT value FROM observations")
    assert not isinstance(error.value, SQLiteLimitExceeded)
