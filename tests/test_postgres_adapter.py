import os

import pytest

from queryproof import (
    Column,
    ForeignKey,
    PostgreSQLLimitExceeded,
    PostgreSQLLimits,
    Schema,
    Table,
    UnsupportedSelect,
    execute_duckdb,
    execute_postgres,
    execute_sqlite,
    same_bag,
)
from queryproof import postgres_adapter


@pytest.fixture
def dsn():
    value = os.environ.get("QUERYPROOF_POSTGRES_DSN")
    if not value:
        pytest.skip("set QUERYPROOF_POSTGRES_DSN for disposable PostgreSQL integration tests")
    return value


@pytest.fixture
def data():
    parents = Table("Parents", (Column("Id", False),), primary_key="ID")
    children = Table(
        "Children",
        (Column("Parent_Id", True), Column("Value", True)),
        foreign_keys=(ForeignKey("parent_id", "parents"),),
    )
    return Schema((children, parents)), {
        "Parents": [(1,), (2,)],
        "Children": [(1, 7), (1, 7), (1, None), (None, -(2**63)), (None, 2**63 - 1)],
    }


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT VALUE FROM CHILDREN;", ((7,), (7,), (None,), (-(2**63),), (2**63 - 1,))),
        ("SELECT DISTINCT value FROM children", ((7,), (None,), (-(2**63),), (2**63 - 1,))),
        ("SELECT COUNT(*), COUNT(value) FROM children", ((5, 4),)),
        ("SELECT value, NULL FROM children WHERE NOT (value IS NULL OR parent_id = 1)", ()),
        ("SELECT -9223372036854775808, +9223372036854775807 FROM parents WHERE id = 1",
         ((-(2**63), 2**63 - 1),)),
        ("SELECT p.id, c.value FROM parents AS p LEFT JOIN children AS c ON p.id = c.parent_id",
         ((1, 7), (1, 7), (1, None), (2, None))),
        ("SELECT p.id, c.value FROM parents AS p JOIN children AS c ON p.id = c.parent_id",
         ((1, 7), (1, 7), (1, None))),
        ("SELECT value, value FROM children WHERE value IS NULL", ((None, None),)),
    ],
)
@pytest.mark.parametrize("engine", ["duckdb", "postgres"])
def test_adapter_bag_parity(engine, request, data, sql, expected):
    schema, fixture = data
    sqlite = execute_sqlite(schema, fixture, sql)
    if engine == "duckdb":
        result = execute_duckdb(schema, fixture, sql)
    else:
        result = execute_postgres(schema, fixture, sql, dsn=request.getfixturevalue("dsn"))
    assert result.engine_version
    assert same_bag(result.rows, sqlite.rows, left_arity=result.arity, right_arity=sqlite.arity)
    assert same_bag(result.rows, expected, left_arity=result.arity, right_arity=sqlite.arity)


@pytest.mark.parametrize(
    "sql", ["DELETE FROM children", "SELECT value FROM children; SELECT 1",
            "SELECT value FROM public.children", "SELECT pg_sleep(1) FROM children"],
)
def test_rejects_sql_before_connecting(data, sql):
    with pytest.raises(UnsupportedSelect):
        execute_postgres(*data, sql, dsn="invalid_connection_option=1")


def test_rejects_invalid_fixture_before_connecting(data):
    schema, fixture = data
    fixture["Children"].append((99, 0))
    with pytest.raises(ValueError, match="foreign key"):
        execute_postgres(schema, fixture, "SELECT value FROM children", dsn="invalid_connection_option=1")


@pytest.mark.parametrize(
    ("limits", "expected"),
    [(PostgreSQLLimits(max_fixture_rows=1), "max_fixture_rows"),
     (PostgreSQLLimits(max_fixture_cells=1), "max_fixture_cells")],
)
def test_fixture_limits_before_connecting(data, limits, expected):
    with pytest.raises(PostgreSQLLimitExceeded) as error:
        execute_postgres(*data, "SELECT value FROM children", dsn="invalid_connection_option=1", limits=limits)
    assert error.value.limit == expected


@pytest.mark.parametrize(
    ("limits", "expected"),
    [(PostgreSQLLimits(max_result_rows=4), "max_result_rows"),
     (PostgreSQLLimits(max_result_cells=9), "max_result_cells")],
)
def test_result_limit_rejects_partial_result(dsn, data, limits, expected):
    with pytest.raises(PostgreSQLLimitExceeded) as error:
        execute_postgres(*data, "SELECT parent_id, value FROM children", dsn=dsn, limits=limits)
    assert error.value.limit == expected


def test_read_only_query_phase_and_session_cleanup(dsn, data, monkeypatch):
    from psycopg import errors

    read_result = postgres_adapter._read_result
    sessions = []

    def observe(connection, *args):
        sessions.append(connection)
        assert connection.execute("SHOW transaction_read_only").fetchone() == ("on",)
        with pytest.raises(errors.ReadOnlySqlTransaction):
            with connection.transaction():
                connection.execute("CREATE TABLE queryproof_forbidden_write (id bigint)")
        return read_result(connection, *args)

    monkeypatch.setattr(postgres_adapter, "_read_result", observe)
    schema, fixture = data
    assert execute_postgres(schema, fixture, "SELECT COUNT(*) FROM children", dsn=dsn).rows == ((5,),)
    empty = {"Parents": [], "Children": []}
    assert execute_postgres(schema, empty, "SELECT COUNT(*) FROM children", dsn=dsn).rows == ((0,),)
    assert len(sessions) == 2 and sessions[0] is not sessions[1]
    assert all(connection.closed for connection in sessions)


def test_statement_timeout(dsn, data, monkeypatch):
    def wait_on_server(connection, *args):
        connection.execute("SET LOCAL statement_timeout = '10ms'")
        connection.execute("SELECT pg_catalog.pg_sleep(0.1)")

    monkeypatch.setattr(postgres_adapter, "_read_result", wait_on_server)
    with pytest.raises(PostgreSQLLimitExceeded) as error:
        execute_postgres(*data, "SELECT COUNT(*) FROM children", dsn=dsn)
    assert error.value.limit == "statement_timeout_ms"


def test_postgres_keyword_rejected_instead_of_resolving_as_expression(dsn):
    schema = Schema((Table("example", (Column("user", True),)),))
    fixture = {"example": [(None,)]}
    query = "SELECT NULL FROM example WHERE user IS NULL"
    assert execute_sqlite(schema, fixture, query).rows == ((None,),)
    with pytest.raises(UnsupportedSelect, match="PostgreSQL keyword"):
        execute_postgres(schema, fixture, query, dsn=dsn)
