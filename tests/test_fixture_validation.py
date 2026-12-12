import sqlite3
from contextlib import closing
from types import MappingProxyType

import pytest

from queryproof import Column, ForeignKey, Schema, Table, validate_fixture


@pytest.fixture
def schema():
    parent = Table(
        "Parent",
        (Column("payload", nullable=True), Column("Id", nullable=False)),
        primary_key="ID",
    )
    child = Table(
        "Child",
        (Column("parent_id", nullable=True), Column("id", nullable=False)),
        primary_key="id",
        foreign_keys=(ForeignKey("PARENT_ID", "PARENT"),),
    )
    bag = Table("Bag", (Column("value", nullable=True),))
    return Schema((child, bag, parent))


def test_valid_fixture_preserves_rows_and_resolves_forward_references(schema):
    rows = {
        "Bag": [(None,), (None,), (-(2**63),), (2**63 - 1,)],
        "Child": ((0, 10), (0, 11), (None, 12)),
        "Parent": ((99, 0),),
    }

    assert validate_fixture(schema, MappingProxyType(rows)) is None
    assert rows["Bag"] == [(None,), (None,), (-(2**63),), (2**63 - 1,)]
    assert rows["Child"] == ((0, 10), (0, 11), (None, 12))


def test_empty_tables_and_nullable_foreign_key_with_empty_parent(schema):
    validate_fixture(schema, {"Parent": [], "Child": [], "Bag": []})
    validate_fixture(schema, {"Child": [(None, 1)], "Parent": [], "Bag": []})


@pytest.mark.parametrize(
    "fixture",
    [
        [],
        {1: [], "Child": [], "Bag": []},
        {"Child": [], "Bag": []},
        {"Parent": [], "Child": [], "Bag": [], "Extra": []},
        {"parent": [], "Child": [], "Bag": []},
    ],
    ids=["not-a-mapping", "non-string-key", "missing", "extra", "wrong-case"],
)
def test_invalid_fixture_coverage(schema, fixture):
    with pytest.raises(ValueError, match="fixture must"):
        validate_fixture(schema, fixture)


@pytest.mark.parametrize("bag", [None, "", b"", {0: (1,)}, iter([(1,)])])
def test_table_bag_requires_list_or_tuple(schema, bag):
    with pytest.raises(ValueError, match="Bag.*list or tuple"):
        validate_fixture(schema, {"Parent": [], "Child": [], "Bag": bag})


@pytest.mark.parametrize("row", [(), (1, 2), [1], 1])
def test_rows_must_be_tuples_with_declared_arity(schema, row):
    with pytest.raises(ValueError, match="Bag.*row 2.*tuple of 1 cells"):
        validate_fixture(schema, {"Parent": [], "Child": [], "Bag": [(0,), row]})


class IntegerSubclass(int):
    pass


@pytest.mark.parametrize(
    "value", [True, False, 1.0, "1", IntegerSubclass(1), -(2**63) - 1, 2**63]
)
def test_only_exact_signed_64_bit_integers_are_valid(schema, value):
    with pytest.raises(ValueError, match="Bag.*'value'.*signed 64-bit"):
        validate_fixture(schema, {"Parent": [], "Child": [], "Bag": [(value,)]})


def test_null_rejected_in_primary_key_and_nonkey_columns(schema):
    with pytest.raises(ValueError, match="Parent.*'Id'.*NULL"):
        validate_fixture(schema, {"Parent": [(0, None)], "Child": [], "Bag": []})
    required = Schema((Table("Required", (Column("value", nullable=False),)),))
    with pytest.raises(ValueError, match="Required.*'value'.*NULL"):
        validate_fixture(required, {"Required": [(None,)]})


@pytest.mark.parametrize("parent_rows", [[(1, 0), (1, 0)], [(1, 0), (2, 0)]])
def test_primary_keys_must_be_unique_even_when_other_cells_differ(schema, parent_rows):
    with pytest.raises(ValueError, match="Parent.*row 2.*'Id'.*duplicate primary key"):
        validate_fixture(schema, {"Parent": parent_rows, "Child": [], "Bag": []})


@pytest.mark.parametrize(
    ("parents", "children", "valid"),
    [
        ([(7, 0)], [(0, 1), (0, 2), (None, 3)], True),
        ([], [(None, 1)], True),
        ([], [(0, 1)], False),
        ([(7, 0)], [(7, 1)], False),
    ],
    ids=["repeated-and-null-references", "null-reference", "empty-parent", "nonkey-value"],
)
def test_foreign_key_validation_agrees_with_sqlite(schema, parents, children, valid):
    fixture = {"Child": children, "Bag": [], "Parent": parents}
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            CREATE TABLE Parent (
                payload INTEGER,
                Id INTEGER NOT NULL PRIMARY KEY
            ) WITHOUT ROWID;
            CREATE TABLE Child (
                parent_id INTEGER REFERENCES Parent(Id),
                id INTEGER NOT NULL PRIMARY KEY
            ) WITHOUT ROWID;
            """
        )
        connection.executemany("INSERT INTO Parent VALUES (?, ?)", parents)
        if valid:
            validate_fixture(schema, fixture)
            connection.executemany("INSERT INTO Child VALUES (?, ?)", children)
        else:
            with pytest.raises(ValueError, match="Child.*'parent_id'.*foreign key"):
                validate_fixture(schema, fixture)
            with pytest.raises(sqlite3.IntegrityError):
                connection.executemany("INSERT INTO Child VALUES (?, ?)", children)
