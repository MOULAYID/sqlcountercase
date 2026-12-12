"""Immutable declarations for QueryProof's initial logical schema."""

import re
from dataclasses import dataclass
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_RESERVED_COLUMNS = {"rowid", "_rowid_", "oid"}


def _validate_name(name: str, role: str) -> None:
    if type(name) is not str or _NAME.fullmatch(name) is None:
        raise ValueError(f"{role} name must be an ASCII SQL identifier")


class ColumnType(StrEnum):
    """Logical cell types supported by the initial schema."""

    INTEGER = "INTEGER"


@dataclass(frozen=True, slots=True)
class Column:
    """A named integer column with explicit nullability."""

    name: str
    nullable: bool
    type: ColumnType = ColumnType.INTEGER

    def __post_init__(self) -> None:
        _validate_name(self.name, "column")
        if self.name.lower() in _RESERVED_COLUMNS:
            raise ValueError(f"reserved column name: {self.name!r}")
        if type(self.nullable) is not bool:
            raise ValueError("column nullability must be a bool")
        if self.type is not ColumnType.INTEGER:
            raise ValueError("column type must be ColumnType.INTEGER")


@dataclass(frozen=True, slots=True)
class ForeignKey:
    """A child column that references another table's primary key."""

    column: str
    references_table: str

    def __post_init__(self) -> None:
        _validate_name(self.column, "foreign key column")
        _validate_name(self.references_table, "foreign key target table")


@dataclass(frozen=True, slots=True)
class Table:
    """An ordered tuple of columns and its optional key declarations."""

    name: str
    columns: tuple[Column, ...]
    primary_key: str | None = None
    foreign_keys: tuple[ForeignKey, ...] = ()

    def __post_init__(self) -> None:
        _validate_name(self.name, "table")
        if self.name.lower().startswith("sqlite_"):
            raise ValueError(f"reserved table name: {self.name!r}")
        if type(self.columns) is not tuple or not self.columns or any(
            type(column) is not Column for column in self.columns
        ):
            raise ValueError("table columns must be a nonempty tuple of Column declarations")
        if type(self.foreign_keys) is not tuple or any(
            type(foreign_key) is not ForeignKey for foreign_key in self.foreign_keys
        ):
            raise ValueError("table foreign keys must be a tuple of ForeignKey declarations")

        columns = {column.name.lower(): column for column in self.columns}
        if len(columns) != len(self.columns):
            raise ValueError(f"duplicate column names in table {self.name!r}")
        if self.primary_key is not None:
            _validate_name(self.primary_key, "primary key column")
            column = columns.get(self.primary_key.lower())
            if column is None or column.nullable:
                raise ValueError(
                    f"primary key {self.primary_key!r} in {self.name!r} "
                    "must name a declared nonnullable column"
                )

        referenced_columns = set()
        for foreign_key in self.foreign_keys:
            child = foreign_key.column.lower()
            if child not in columns:
                raise ValueError(f"unknown foreign key column {foreign_key.column!r} in {self.name!r}")
            if child in referenced_columns:
                raise ValueError(
                    f"multiple foreign keys for column {foreign_key.column!r} in {self.name!r}"
                )
            referenced_columns.add(child)


@dataclass(frozen=True, slots=True)
class Schema:
    """A catalog with unique table names and acyclic foreign key dependencies."""

    tables: tuple[Table, ...]

    def __post_init__(self) -> None:
        if type(self.tables) is not tuple or not self.tables or any(
            type(table) is not Table for table in self.tables
        ):
            raise ValueError("schema tables must be a nonempty tuple of Table declarations")

        tables = {table.name.lower(): table for table in self.tables}
        if len(tables) != len(self.tables):
            raise ValueError("duplicate table names in schema")

        dependencies: TopologicalSorter[str] = TopologicalSorter()
        for name, table in tables.items():
            dependencies.add(name)
            for foreign_key in table.foreign_keys:
                target = foreign_key.references_table.lower()
                parent = tables.get(target)
                if parent is None:
                    raise ValueError(
                        f"unknown foreign key target {foreign_key.references_table!r} in {table.name!r}"
                    )
                if parent.primary_key is None:
                    raise ValueError(f"foreign key target {parent.name!r} must have a primary key")
                dependencies.add(name, target)

        try:
            dependencies.prepare()
        except CycleError as error:
            raise ValueError("foreign key dependencies must be acyclic") from error


def _tables_in_load_order(schema: Schema) -> tuple[Table, ...]:
    tables = {table.name.lower(): table for table in schema.tables}
    dependencies = {
        name: [key.references_table.lower() for key in table.foreign_keys]
        for name, table in tables.items()
    }
    return tuple(tables[name] for name in TopologicalSorter(dependencies).static_order())
