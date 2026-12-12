import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from queryproof import Column, ForeignKey, Schema, Table, UnsupportedSelect, admit_select


@pytest.fixture
def schema():
    parent = Table(
        "Parent", (Column("Id", nullable=False), Column("Value", nullable=True)), primary_key="Id"
    )
    child = Table(
        "Child", (Column("Id", nullable=False), Column("Parent_Id", nullable=True)),
        primary_key="Id", foreign_keys=(ForeignKey("Parent_Id", "Parent"),),
    )
    extra = Table("Extra", (Column("Parent_Id", nullable=True), Column("Other", nullable=True)))
    return Schema((parent, child, extra))


def test_bindings_preserve_declarations_and_query_occurrence_order(schema):
    sql = (
        "select C.ID, (value), Parent_Id from parent AS P "
        "left outer join CHILD as c ON ((p.id) = (C.parent_id)) "
        "where NOT (p.value IS NULL) AND (C.id >= -2 OR p.Id <> +1);"
    )
    result = admit_select(sql, schema)
    assert result.sql == sql
    assert result.arity == 3
    assert [(source.name, source.table.name) for source in result.sources] == [
        ("P", "Parent"), ("c", "Child")
    ]
    assert [(item.source.name, item.column.name) for item in result.columns] == [
        ("c", "Id"),
        ("P", "Value"),
        ("c", "Parent_Id"),
        ("P", "Id"),
        ("c", "Parent_Id"),
        ("P", "Value"),
        ("c", "Id"),
        ("P", "Id"),
    ]
    assert result.columns[0].column is schema.tables[1].columns[0]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (" \nSELECT DISTINCT ((value)), NULL FROM parent;", [(None, None), (2, None)]),
        ("SELECT COUNT(*), COUNT(p.value) FROM parent AS p", [(3, 2)]),
        ("SELECT - 9223372036854775808, +9223372036854775807 FROM parent WHERE id = 1",
         [(-(2**63), 2**63 - 1)]),
        ("SELECT id FROM parent WHERE NOT NOT (id = 1) OR id = 2 AND id = 3", [(1,)]),
        ("SELECT id FROM parent WHERE ((value) IS NOT NULL AND value <= 2)", [(2,), (3,)]),
        ("SELECT a.id FROM parent AS a JOIN parent AS b ON a.id = b.id WHERE a.id > 2", [(3,)]),
        ("SELECT c.id FROM parent AS p INNER JOIN child AS c ON c.parent_id = p.id", [(10,), (11,)]),
        ("SELECT p.id, c.id FROM parent AS p LEFT JOIN child AS c ON c.parent_id = p.id",
         [(1, 10), (2, 11), (3, None)]),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON value = c.parent_id "
         "JOIN extra AS e ON c.id = e.other", [(2,), (3,)]),
        ("SELECT e.other FROM parent AS p JOIN child AS c ON p.id = c.parent_id "
         "JOIN extra AS e ON c.id = e.other", [(10,), (11,)]),
    ],
)
def test_admitted_queries_execute_on_sqlite(schema, sql, expected):
    admitted = admit_select(sql, schema)
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(
            """
            CREATE TABLE Parent (Id INTEGER PRIMARY KEY, Value INTEGER);
            CREATE TABLE Child (Id INTEGER PRIMARY KEY, Parent_Id INTEGER);
            CREATE TABLE Extra (Parent_Id INTEGER, Other INTEGER);
            INSERT INTO Parent VALUES (1, NULL), (2, 2), (3, 2);
            INSERT INTO Child VALUES (10, 1), (11, 2);
            INSERT INTO Extra VALUES (1, 10), (2, 11);
            """
        )
        cursor = connection.execute(admitted.sql)
        assert len(cursor.description) == admitted.arity
        rows = cursor.fetchall()
        assert all(cell is None or type(cell) is int for row in rows for cell in row)
        assert Counter(rows) == Counter(expected)


def test_count_can_be_used_as_a_column_name():
    table = Table("Stats", (Column("count", nullable=True),))
    result = admit_select("SELECT count FROM stats", Schema((table,)))
    assert result.columns[0].column is table.columns[0]


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT value FROM missing", "unknown table"),
        ("SELECT value FROM main.parent", "schema-qualified"),
        ("SELECT rowid FROM parent", "unknown column"),
        ("SELECT p._rowid_ FROM parent AS p", "unknown column"),
        ("SELECT parent.value FROM parent AS p", "unknown source"),
        ("SELECT id FROM parent JOIN child ON parent.id = child.parent_id", "ambiguous column"),
        ("SELECT p.missing FROM parent AS p", "unknown column"),
        ("SELECT p.id FROM parent AS p JOIN child AS P ON p.id = P.parent_id",
         "duplicate source"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON p.id = p.value",
         "reference the new source"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON c.id = c.parent_id",
         "preceding source"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON c.id = p.id + 1",
         "unexpected tokens"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON c.parent_id = 1",
         "equality between two columns"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON c.parent_id <> p.id",
         "equality between two columns"),
        ("SELECT p.id FROM parent AS p JOIN child AS c ON c.parent_id = e.other "
         "JOIN extra AS e ON c.parent_id = e.other", "preceding source"),
    ],
)
def test_binding_and_join_rejections(schema, sql, message):
    with pytest.raises(UnsupportedSelect, match=message):
        admit_select(sql, schema)


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "SELECT id",
        "DELETE FROM parent",
        "WITH q AS (SELECT id FROM parent) SELECT id FROM q",
        "SELECT id FROM parent; SELECT id FROM parent",
        "SELECT id FROM parent;;",
        "SELECT id FROM parent; -- trailing comment",
        "SELECT id /* comment */ FROM parent",
        "SELECT id FROM parent\x00",
        "SELECT id\u00a0FROM parent",
        "SELECT * FROM parent",
        "SELECT parent.* FROM parent",
        'SELECT "id" FROM parent',
        "SELECT id AS identifier FROM parent",
        "SELECT id FROM parent p",
        "SELECT DISTINCT COUNT(*) FROM parent",
        "SELECT COUNT(*), id FROM parent",
        "SELECT COUNT(DISTINCT value) FROM parent",
        "SELECT COUNT(NULL) FROM parent",
        "SELECT COUNT(id + 1) FROM parent",
        "SELECT COUNT(*) OVER () FROM parent",
        "SELECT COUNT(*) FILTER (WHERE id = 1) FROM parent",
        "SELECT CURRENT_DATE FROM parent",
        "SELECT RANDOM() FROM parent",
        "SELECT CAST(id AS INTEGER) FROM parent",
        "SELECT TRUE FROM parent",
        "SELECT '1' FROM parent",
        "SELECT 1.0 FROM parent",
        "SELECT 0x1 FROM parent",
        "SELECT ? FROM parent",
        "SELECT (SELECT id FROM child) FROM parent",
        "SELECT id FROM parent WHERE id",
        "SELECT id FROM parent WHERE id + 1 = 2",
        "SELECT id FROM parent WHERE id != 1",
        "SELECT id FROM parent WHERE id IS 1",
        "SELECT id FROM parent WHERE id = 1 = 2",
        "SELECT id = 1 FROM parent",
        "SELECT p.id FROM parent AS p JOIN child USING (id)",
        "SELECT p.id FROM parent AS p NATURAL JOIN child",
        "SELECT p.id FROM parent AS p CROSS JOIN child",
        "SELECT p.id FROM parent AS p RIGHT JOIN child ON p.id = child.parent_id",
        "SELECT id FROM parent, child",
        "SELECT id FROM parent GROUP BY id",
        "SELECT COUNT(*) FROM parent HAVING COUNT(*) > 0",
        "SELECT id FROM parent ORDER BY id",
        "SELECT id FROM parent LIMIT 1",
        "SELECT id FROM parent UNION SELECT id FROM child",
        "SELECT id FROM parent COLLATE BINARY",
        "SELECT 9223372036854775808 FROM parent",
        "SELECT -9223372036854775809 FROM parent",
    ],
)
def test_unsupported_grammar_fails_closed(schema, sql):
    with pytest.raises(UnsupportedSelect):
        admit_select(sql, schema)


def test_reserved_keyword_cannot_be_used_as_an_unquoted_column(schema):
    table = Table("Words", (Column("current_date", nullable=True),))
    with pytest.raises(UnsupportedSelect, match="non-keyword"):
        admit_select("SELECT current_date FROM words", Schema((*schema.tables, table)))


def test_later_source_makes_join_column_ambiguous_in_sqlite(schema):
    sql = (
        "SELECT p.id FROM parent AS p JOIN child AS c ON p.id = parent_id "
        "JOIN extra AS e ON c.id = e.other"
    )
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(
            "CREATE TABLE Parent (Id INTEGER, Value INTEGER);"
            "CREATE TABLE Child (Id INTEGER, Parent_Id INTEGER);"
            "CREATE TABLE Extra (Parent_Id INTEGER, Other INTEGER);"
        )
        with pytest.raises(sqlite3.OperationalError, match="ambiguous column"):
            connection.execute(sql)
    with pytest.raises(UnsupportedSelect, match="ambiguous column"):
        admit_select(sql, schema)


def test_admission_limits_fail_with_structured_rejection(schema):
    with pytest.raises(UnsupportedSelect, match="nesting"):
        admit_select("SELECT " + "(" * 100 + "id" + ")" * 100 + " FROM parent", schema)
    with pytest.raises(UnsupportedSelect, match="characters"):
        admit_select("SELECT id FROM parent" + " " * 65_536, schema)
