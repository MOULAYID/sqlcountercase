from dataclasses import FrozenInstanceError

import pytest

from queryproof import Column, ColumnType, ForeignKey, Schema, Table


def test_schema_keeps_declaration_order_and_resolves_keys_case_insensitively():
    parent = Table("Parent", (Column("ID", nullable=False),), primary_key="id")
    child = Table(
        "Child",
        (Column("first_parent", nullable=True), Column("Second_Parent", nullable=False)),
        foreign_keys=(ForeignKey("FIRST_PARENT", "parent"), ForeignKey("second_parent", "PARENT")),
    )
    leaf = Table(
        "Leaf",
        (Column("id", nullable=False),),
        primary_key="id",
        foreign_keys=(ForeignKey("id", "PARENT"),),
    )
    schema = Schema((child, leaf, parent))

    assert schema.tables == (child, leaf, parent)
    assert [column.name for column in child.columns] == ["first_parent", "Second_Parent"]
    assert [column.nullable for column in child.columns] == [True, False]
    assert child.primary_key is None
    assert parent.foreign_keys == ()
    assert parent.columns[0].type is ColumnType.INTEGER
    with pytest.raises(FrozenInstanceError):
        parent.name = "Renamed"


def test_acyclic_multi_level_references_are_valid():
    parent = Table("Parent", (Column("id", nullable=False),), primary_key="id")
    middle = Table(
        "Middle",
        (Column("id", nullable=False),),
        primary_key="id",
        foreign_keys=(ForeignKey("id", "Parent"),),
    )
    leaf = Table("Leaf", (Column("id", nullable=True),), foreign_keys=(ForeignKey("id", "Middle"),))
    assert Schema((leaf, middle, parent)).tables == (leaf, middle, parent)


@pytest.mark.parametrize("name", ["", "café", "1value", "value\n", "a.b", "RoWiD", "_ROWID_", "OID"])
def test_invalid_or_reserved_column_names(name):
    with pytest.raises(ValueError, match="column name"):
        Column(name, nullable=True)


@pytest.mark.parametrize("name", ["some table", "sQLite_hidden"])
def test_invalid_or_reserved_table_names(name):
    with pytest.raises(ValueError, match="table name"):
        Table(name, (Column("value", nullable=True),))


@pytest.mark.parametrize("nullable", [1, None, "false"])
def test_nullability_must_be_boolean(nullable):
    with pytest.raises(ValueError, match="nullability"):
        Column("value", nullable=nullable)


@pytest.mark.parametrize("type_", ["INTEGER", "TEXT"])
def test_column_type_requires_supported_enum(type_):
    with pytest.raises(ValueError, match="ColumnType.INTEGER"):
        Column("value", nullable=True, type=type_)


def test_schema_requires_a_nonempty_tuple_of_tables():
    with pytest.raises(ValueError, match="nonempty tuple"):
        Schema(())
    with pytest.raises(ValueError, match="tuple of Table"):
        Schema(["table"])


def test_table_requires_a_nonempty_tuple_of_columns_and_typed_foreign_keys():
    with pytest.raises(ValueError, match="nonempty tuple"):
        Table("T", ())
    with pytest.raises(ValueError, match="tuple of Column"):
        Table("T", ("value",))
    with pytest.raises(ValueError, match="tuple of ForeignKey"):
        Table("T", (Column("value", nullable=True),), foreign_keys=(("value", "Parent"),))


def test_duplicate_names_use_ascii_case_insensitive_identity():
    with pytest.raises(ValueError, match="duplicate column"):
        Table("T", (Column("ID", nullable=False), Column("id", nullable=True)))
    columns = (Column("value", nullable=True),)
    with pytest.raises(ValueError, match="duplicate table"):
        Schema((Table("T", columns), Table("t", columns)))


@pytest.mark.parametrize("primary_key", ["missing", "VALUE", ("value", "other")])
def test_primary_key_requires_one_declared_nonnullable_column(primary_key):
    columns = (Column("value", nullable=True), Column("other", nullable=False))
    with pytest.raises(ValueError, match="primary key"):
        Table("T", columns, primary_key=primary_key)


def test_foreign_keys_require_declared_child_columns_and_unique_child_declarations():
    columns = (Column("value", nullable=True),)
    with pytest.raises(ValueError, match="unknown foreign key column"):
        Table("T", columns, foreign_keys=(ForeignKey("missing", "Parent"),))
    with pytest.raises(ValueError, match="multiple foreign keys"):
        Table("T", columns, foreign_keys=(ForeignKey("value", "A"), ForeignKey("VALUE", "B")))
    with pytest.raises(ValueError, match="foreign key target table name"):
        ForeignKey("value", "other.parent")


def test_foreign_key_requires_a_declared_parent_with_a_primary_key():
    columns = (Column("id", nullable=False),)
    child = Table("Child", columns, foreign_keys=(ForeignKey("id", "Parent"),))
    with pytest.raises(ValueError, match="unknown foreign key target"):
        Schema((child,))
    with pytest.raises(ValueError, match="must have a primary key"):
        Schema((child, Table("Parent", columns)))


@pytest.mark.parametrize(
    "references",
    [("A",), ("B", "A"), ("B", "C", "A")],
    ids=["self-reference", "two-table-cycle", "three-table-cycle"],
)
def test_schema_rejects_foreign_key_cycles(references):
    tables = tuple(
        Table(name, (Column("id", nullable=False),), "id", (ForeignKey("id", target),))
        for name, target in zip("ABC", references)
    )
    with pytest.raises(ValueError, match="acyclic"):
        Schema(tables)
