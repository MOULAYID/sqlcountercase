"""Engine-backed examples for the MVP SELECT and key contract."""

import sqlite3
from collections import Counter

import pytest

from queryproof import same_bag


@pytest.fixture
def database():
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        connection.executescript(
            """
            CREATE TABLE parent (
                id INTEGER NOT NULL PRIMARY KEY
            ) WITHOUT ROWID;
            CREATE TABLE child (
                id INTEGER NOT NULL PRIMARY KEY,
                parent_id INTEGER REFERENCES parent(id),
                required_parent_id INTEGER NOT NULL REFERENCES parent(id)
            ) WITHOUT ROWID;
            CREATE TABLE value_bag (value INTEGER);
            """
        )
        yield connection
    finally:
        connection.close()


def insert_parents(database, *ids):
    database.executemany("INSERT INTO parent VALUES (?)", ((value,) for value in ids))


@pytest.mark.parametrize(
    ("statement", "row"),
    [
        ("INSERT INTO parent VALUES (?)", (None,)),
        ("INSERT INTO parent VALUES (?)", (1,)),
        ("INSERT INTO child VALUES (?, ?, ?)", (10, 99, 1)),
        ("INSERT INTO child VALUES (?, ?, ?)", (10, None, 99)),
        ("INSERT INTO child VALUES (?, ?, ?)", (10, None, None)),
    ],
    ids=["null-primary-key", "duplicate-primary-key", "orphan-optional-key",
         "orphan-required-key", "null-required-key"],
)
def test_invalid_key_rows_are_rejected(database, statement, row):
    insert_parents(database, 1)
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(statement, row)
    assert database.execute("SELECT id FROM parent").fetchall() == [(1,)]
    assert database.execute("SELECT id FROM child").fetchall() == []


def test_nullable_and_repeated_foreign_keys(database):
    insert_parents(database, 1)
    database.executemany(
        "INSERT INTO child VALUES (?, ?, ?)", [(10, 1, 1), (11, 1, 1), (12, None, 1)]
    )
    rows = database.execute("SELECT parent_id FROM child").fetchall()
    assert Counter(rows) == Counter({(1,): 2, (None,): 1})


def test_parent_first_loading_with_immediate_foreign_keys(database):
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("INSERT INTO child VALUES (?, ?, ?)", (10, None, 1))
    insert_parents(database, 1)
    database.execute("INSERT INTO child VALUES (?, ?, ?)", (10, None, 1))
    assert database.execute("SELECT id FROM child").fetchall() == [(10,)]


def test_ordinary_rowid_primary_key_can_rewrite_null(database):
    database.execute("CREATE TABLE rowid_example (id INTEGER NOT NULL PRIMARY KEY)")
    database.execute("INSERT INTO rowid_example VALUES (?)", (None,))
    assert database.execute("SELECT id FROM rowid_example").fetchall() == [(1,)]


@pytest.mark.parametrize(
    ("predicate", "expected"),
    [
        ("value = NULL", []),
        ("NOT (value = 0)", [(1,)]),
        ("value IS NULL", [(None,)]),
        ("value IS NOT NULL", [(0,), (1,)]),
        ("value = 0 AND 1 = 0", []),
        ("value = 0 OR 1 = 1", [(None,), (0,), (1,)]),
        ("NOT (value = 0 AND 1 = 0)", [(None,), (0,), (1,)]),
        ("NOT (value = 0 OR 1 = 0)", [(1,)]),
    ],
)
def test_where_three_valued_logic(database, predicate, expected):
    database.executemany("INSERT INTO value_bag VALUES (?)", [(None,), (0,), (1,)])
    rows = database.execute(f"SELECT value FROM value_bag WHERE {predicate}").fetchall()
    assert Counter(rows) == Counter(expected)


def test_distinct_and_count_on_keyless_bag(database):
    counts = "SELECT COUNT(*), COUNT(value) FROM value_bag"
    assert database.execute(counts).fetchall() == [(0, 0)]
    database.executemany("INSERT INTO value_bag VALUES (?)", [(None,), (None,), (1,), (1,)])
    plain = database.execute("SELECT value FROM value_bag").fetchall()
    assert Counter(plain) == Counter({(None,): 2, (1,): 2})
    distinct = database.execute("SELECT DISTINCT value FROM value_bag").fetchall()
    assert Counter(distinct) == Counter({(None,): 1, (1,): 1})
    assert database.execute(counts).fetchall() == [(4, 2)]


def test_left_join_null_extension_and_post_join_filter(database):
    insert_parents(database, 1, 2)
    database.executemany(
        "INSERT INTO child VALUES (?, ?, ?)", [(10, 1, 1), (11, 1, 1), (12, None, 1)]
    )
    joined = "FROM parent AS p LEFT JOIN child AS c ON p.id = c.parent_id"
    left = database.execute(f"SELECT p.id, c.id {joined}").fetchall()
    inner = database.execute(f"SELECT p.id, c.id {joined.replace('LEFT', 'INNER')}").fetchall()
    unmatched = database.execute(f"SELECT p.id {joined} WHERE c.id IS NULL").fetchall()
    counts = database.execute(f"SELECT COUNT(*), COUNT(c.id) {joined}").fetchall()
    assert Counter(left) == Counter([(1, 10), (1, 11), (2, None)])
    assert Counter(inner) == Counter([(1, 10), (1, 11)])
    assert unmatched == [(2,)]
    assert counts == [(3, 2)]


def test_self_join_uses_distinct_aliases(database):
    insert_parents(database, 1, 2)
    rows = database.execute(
        "SELECT a.id, b.id FROM parent AS a JOIN parent AS b ON a.id = b.id"
    ).fetchall()
    assert Counter(rows) == Counter([(1, 1), (2, 2)])


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id FROM parent AS a JOIN parent AS b ON a.id = b.id",
        "SELECT parent.id FROM parent AS a",
    ],
    ids=["ambiguous-column", "alias-hides-table-name"],
)
def test_invalid_column_binding_is_rejected_by_sqlite(database, query):
    with pytest.raises(sqlite3.OperationalError):
        database.execute(query)


def test_empty_results_keep_projection_arity(database):
    left = database.execute("SELECT value FROM value_bag")
    right = database.execute("SELECT value, NULL FROM value_bag")
    left_rows = left.fetchall()
    right_rows = right.fetchall()
    assert left_rows == right_rows == []
    assert not same_bag(
        left_rows, right_rows, left_arity=len(left.description), right_arity=len(right.description)
    )


def test_signed_integer_literal_boundaries(database):
    insert_parents(database, 1)
    row = database.execute("SELECT -9223372036854775808, 9223372036854775807 FROM parent")
    assert row.fetchall() == [(-(2**63), 2**63 - 1)]
