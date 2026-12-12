"""Check fixed witness observations against independent database engines."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "benchmarks/comparison/cases.json").read_text(encoding="utf-8"))
EXPECTED_SHARED_ROWS = {
    "count-null": ([(1,)], [(0,)]),
    "inclusive-bound": ([], [(0,)]),
    "distinct-duplicates": ([(1,), (1,)], [(1,)]),
    "null-negation": ([], [(None,)]),
    "empty-aggregate": ([(0,)], []),
    "count-nonnull-control": ([(2,)], [(2,)]),
    "reversed-predicate-control": ([(-1,)], [(-1,)]),
}


@pytest.fixture(params=["sqlite", "duckdb"])
def database(request):
    engine = request.param
    connect = sqlite3.connect if engine == "sqlite" else duckdb.connect
    with closing(connect(":memory:")) as connection:
        if engine == "sqlite":
            connection.execute("PRAGMA foreign_keys = ON")
            assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        yield engine, connection


def observation(connection, sql):
    cursor = connection.execute(sql)
    arity = len(cursor.description)
    rows = cursor.fetchall()
    assert all(
        len(row) == arity and all(cell is None or type(cell) is int for cell in row)
        for row in rows
    )
    return arity, Counter(rows)


@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_shared_sql_cases(database, case):
    _, connection = database
    connection.execute(CORPUS["schema"])
    rows = list(enumerate(case["fixture"], start=1))
    if rows:
        connection.executemany("INSERT INTO observations VALUES (?, ?)", rows)
    left = observation(connection, case["left"])
    right = observation(connection, case["right"])
    expected_left, expected_right = EXPECTED_SHARED_ROWS[case["id"]]
    assert left == (1, Counter(expected_left))
    assert right == (1, Counter(expected_right))
    assert (left != right) == (case["expected"] == "inequivalent")


def test_version_one_example_observations(database):
    _, connection = database
    witness = json.loads((ROOT / "examples/count_null.witness.json").read_text(encoding="utf-8"))
    fixture = [
        tuple(None if cell is None else int(cell) for cell in row)
        for row in witness["fixture"]["observations"]
    ]
    connection.execute("CREATE TABLE observations (value INTEGER)")
    connection.executemany("INSERT INTO observations VALUES (?)", fixture)
    for query in witness["queries"].values():
        expected = query["expected"]
        rows = [tuple(None if cell is None else int(cell) for cell in row) for row in expected["rows"]]
        assert observation(connection, query["sql"]) == (expected["arity"], Counter(rows))


def test_empty_result_arity_as_witness(database):
    _, connection = database
    connection.execute("CREATE TABLE observations (value INTEGER)")
    assert observation(connection, "SELECT value FROM observations") == (1, Counter())
    assert observation(connection, "SELECT value, NULL FROM observations") == (2, Counter())


def test_signed_integer_domain_witness(database):
    engine, connection = database
    column_type = "INTEGER" if engine == "sqlite" else "BIGINT"
    connection.execute(f"CREATE TABLE observations (value {column_type})")
    lower, upper = -(2**63), 2**63 - 1
    connection.executemany("INSERT INTO observations VALUES (?)", [(lower,), (upper,), (None,)])
    left = observation(connection, "SELECT value FROM observations WHERE value >= -9223372036854775808")
    right = observation(connection, "SELECT value FROM observations WHERE value > -9223372036854775808")
    assert left == (1, Counter({(lower,): 1, (upper,): 1}))
    assert right == (1, Counter({(upper,): 1}))


def create_keyed_tables(engine, connection):
    suffix = " WITHOUT ROWID" if engine == "sqlite" else ""
    connection.execute(f"CREATE TABLE parent (id INTEGER NOT NULL PRIMARY KEY){suffix}")
    connection.execute(
        "CREATE TABLE child (id INTEGER NOT NULL PRIMARY KEY, "
        f"parent_id INTEGER REFERENCES parent(id)){suffix}"
    )


def test_left_join_witness_with_nullable_foreign_key(database):
    engine, connection = database
    create_keyed_tables(engine, connection)
    connection.executemany("INSERT INTO parent VALUES (?)", [(1,), (2,)])
    connection.executemany("INSERT INTO child VALUES (?, ?)", [(10, 1), (11, 1), (12, None)])

    left = observation(
        connection, "SELECT p.id, c.id FROM parent AS p LEFT JOIN child AS c ON p.id = c.parent_id"
    )
    right = observation(
        connection, "SELECT p.id, c.id FROM parent AS p INNER JOIN child AS c ON p.id = c.parent_id"
    )
    assert left == (2, Counter({(1, 10): 1, (1, 11): 1, (2, None): 1}))
    assert right == (2, Counter({(1, 10): 1, (1, 11): 1}))


@pytest.mark.parametrize(
    ("statement", "parameters"),
    [
        ("INSERT INTO parent VALUES (?)", (None,)),
        ("INSERT INTO parent VALUES (?)", (1,)),
        ("INSERT INTO child VALUES (?, ?)", (10, 9)),
    ],
    ids=["null-primary-key", "duplicate-primary-key", "orphan-foreign-key"],
)
def test_invalid_fixtures_are_rejected(database, statement, parameters):
    engine, connection = database
    create_keyed_tables(engine, connection)
    connection.execute("INSERT INTO parent VALUES (?)", (1,))
    error = sqlite3.IntegrityError if engine == "sqlite" else duckdb.ConstraintException
    with pytest.raises(error):
        connection.execute(statement, parameters)


def test_sqlite_integer_affinity_and_duckdb_integer_width_differ():
    with closing(sqlite3.connect(":memory:")) as sqlite, closing(duckdb.connect(":memory:")) as duck:
        for connection in (sqlite, duck):
            connection.execute("CREATE TABLE observations (value INTEGER)")
            connection.execute("INSERT INTO observations VALUES (?)", (2**31 - 1,))
        sqlite.execute("INSERT INTO observations VALUES (?)", (2**31,))
        with pytest.raises(duckdb.ConversionException):
            duck.execute("INSERT INTO observations VALUES (?)", (2**31,))
        assert observation(sqlite, "SELECT value FROM observations") == (
            1, Counter({(2**31 - 1,): 1, (2**31,): 1})
        )
        assert observation(duck, "SELECT value FROM observations") == (1, Counter({(2**31 - 1,): 1}))


def test_ordinary_integer_primary_key_handles_null_differently():
    with closing(sqlite3.connect(":memory:")) as sqlite, closing(duckdb.connect(":memory:")) as duck:
        for connection in (sqlite, duck):
            connection.execute("CREATE TABLE parent (id INTEGER NOT NULL PRIMARY KEY)")
        sqlite.execute("INSERT INTO parent VALUES (?)", (None,))
        with pytest.raises(duckdb.ConstraintException):
            duck.execute("INSERT INTO parent VALUES (?)", (None,))
        assert observation(sqlite, "SELECT id FROM parent") == (1, Counter({(1,): 1}))
        assert observation(duck, "SELECT id FROM parent") == (1, Counter())
