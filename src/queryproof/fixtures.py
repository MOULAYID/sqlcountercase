"""Validate logical fixtures and enumerate the one-column example."""

from collections.abc import Callable, Iterator, Mapping
from itertools import combinations_with_replacement

from ._values import Row, is_int64
from .schema import Schema, Table

_DOMAIN = (None, -1, 0, 1)


def validate_fixture(
    schema: Schema, fixture: Mapping[str, list[Row] | tuple[Row, ...]]
) -> None:
    """Raise ValueError unless the fixture satisfies the declared schema.

    Every table must appear under its exact declared name, including empty
    tables. Rows must be tuples. This function does not modify the fixture.
    """
    if type(schema) is not Schema:
        raise ValueError("fixture schema must be a Schema declaration")
    if not isinstance(fixture, Mapping) or any(type(name) is not str for name in fixture):
        raise ValueError("fixture must be a mapping with string table names")
    expected_names = {table.name for table in schema.tables}
    if set(fixture) != expected_names:
        raise ValueError("fixture must contain exactly the declared table names")

    positions = {
        table.name: {column.name.lower(): index for index, column in enumerate(table.columns)}
        for table in schema.tables
    }
    primary_keys: dict[str, set[int]] = {}
    for table in schema.tables:
        primary_index = (
            positions[table.name][table.primary_key.lower()]
            if table.primary_key is not None
            else None
        )
        primary_keys[table.name.lower()] = _validate_rows(table, fixture[table.name], primary_index)

    for table in schema.tables:
        for foreign_key in table.foreign_keys:
            index = positions[table.name][foreign_key.column.lower()]
            parent_keys = primary_keys[foreign_key.references_table.lower()]
            for number, row in enumerate(fixture[table.name], start=1):
                value = row[index]
                if value is not None and value not in parent_keys:
                    raise ValueError(
                        f"table {table.name!r}, row {number}, column "
                        f"{table.columns[index].name!r}: foreign key has no matching "
                        f"primary key in {foreign_key.references_table!r}"
                    )


def _snapshot_fixture(
    schema: Schema,
    fixture: Mapping[str, list[Row] | tuple[Row, ...]],
    max_rows: int,
    max_cells: int,
    limit_error: Callable[[str], Exception],
) -> dict[str, tuple[Row, ...]]:
    expected_names = {table.name for table in schema.tables}
    if not isinstance(fixture, Mapping) or len(fixture) != len(expected_names) or any(
        type(name) is not str or name not in expected_names for name in fixture
    ):
        raise ValueError("fixture must contain exactly the declared table names")

    snapshot = {}
    rows_remaining, cells_remaining = max_rows, max_cells
    for table in schema.tables:
        rows = fixture[table.name]
        if type(rows) not in (list, tuple):
            raise ValueError(f"rows for table {table.name!r} must be a list or tuple")
        width = len(table.columns)
        cap = min(rows_remaining, cells_remaining // width)
        copied = tuple(rows[:cap + 1])
        rows_remaining -= len(copied)
        cells_remaining -= len(copied) * width
        if rows_remaining < 0:
            raise limit_error("max_fixture_rows")
        if cells_remaining < 0:
            raise limit_error("max_fixture_cells")
        snapshot[table.name] = copied
    return snapshot


def _validate_rows(
    table: Table, rows: list[Row] | tuple[Row, ...], primary_index: int | None
) -> set[int]:
    if type(rows) not in (list, tuple):
        raise ValueError(f"rows for table {table.name!r} must be a list or tuple")

    keys: set[int] = set()
    for number, row in enumerate(rows, start=1):
        if type(row) is not tuple or len(row) != len(table.columns):
            raise ValueError(
                f"table {table.name!r}, row {number}: expected a tuple of {len(table.columns)} cells"
            )
        for column, value in zip(table.columns, row):
            if value is None and not column.nullable:
                raise ValueError(
                    f"table {table.name!r}, row {number}, column {column.name!r}: "
                    "expected a non-NULL value"
                )
            if value is not None and not is_int64(value):
                raise ValueError(
                    f"table {table.name!r}, row {number}, column {column.name!r}: "
                    "expected a signed 64-bit integer"
                )
        if primary_index is not None:
            key = row[primary_index]
            assert key is not None  # The schema requires a nonnullable primary key.
            if key in keys:
                raise ValueError(
                    f"table {table.name!r}, row {number}, column "
                    f"{table.columns[primary_index].name!r}: duplicate primary key"
                )
            keys.add(key)
    return keys


def observation_fixtures(max_rows: int = 2) -> Iterator[tuple[int | None, ...]]:
    """Return bags of nullable integers in increasing cardinality."""
    if type(max_rows) is not int or not 0 <= max_rows <= 4:
        raise ValueError("max_rows must be an integer from 0 to 4")
    return (
        fixture
        for size in range(max_rows + 1)
        for fixture in combinations_with_replacement(_DOMAIN, size)
    )
