"""Deterministic enumeration of bounded, key-aware fixtures."""

from collections.abc import Iterator
from itertools import combinations, product
from math import prod

from ._values import Fixture, Row, is_int64
from .schema import Schema, Table, _tables_in_load_order

_Domains = tuple[tuple[int | None, ...], ...]


def generate_fixtures(
    schema: Schema,
    *,
    max_rows_per_table: int = 2,
    integer_domain: tuple[int, ...] = (-1, 0, 1),
) -> Iterator[Fixture]:
    """Yield every valid fixture in the finite domain and per-table bound.

    Row order is canonical for each table bag. Input domain order determines
    enumeration order. Each yielded mapping is independent.
    """
    if type(schema) is not Schema:
        raise ValueError("fixture generation requires a Schema declaration")
    if type(max_rows_per_table) is not int or max_rows_per_table < 0:
        raise ValueError("max_rows_per_table must be a nonnegative integer")
    if (
        type(integer_domain) is not tuple
        or not integer_domain
        or any(not is_int64(value) for value in integer_domain)
        or len(set(integer_domain)) != len(integer_domain)
    ):
        raise ValueError("integer_domain must be a nonempty tuple of distinct signed 64-bit integers")
    return _enumerate_fixtures(schema, max_rows_per_table, integer_domain)


def _enumerate_fixtures(
    schema: Schema, max_rows: int, integer_domain: tuple[int, ...]
) -> Iterator[Fixture]:
    tables = _tables_in_load_order(schema)
    primary_keys = {
        table.name.lower(): (table.name, index)
        for table in tables
        if table.primary_key is not None
        for index, column in enumerate(table.columns)
        if column.name.lower() == table.primary_key.lower()
    }
    fixture: Fixture = {}
    pending = [_table_bags(tables[0], fixture, primary_keys, max_rows, integer_domain)]
    while pending:
        index = len(pending) - 1
        table = tables[index]
        rows = next(pending[-1], None)
        if rows is None:
            pending.pop()
            del fixture[table.name]
            continue
        fixture[table.name] = rows
        if index + 1 == len(tables):
            yield {declared.name: fixture[declared.name] for declared in schema.tables}
        else:
            pending.append(
                _table_bags(tables[index + 1], fixture, primary_keys, max_rows, integer_domain)
            )


def _table_bags(
    table: Table,
    fixture: Fixture,
    primary_keys: dict[str, tuple[str, int]],
    max_rows: int,
    integer_domain: tuple[int, ...],
) -> Iterator[tuple[Row, ...]]:
    yield ()
    if max_rows == 0:
        return

    targets = {
        key.column.lower(): primary_keys[key.references_table.lower()] for key in table.foreign_keys
    }
    domains: list[tuple[int | None, ...]] = []
    for column in table.columns:
        target = targets.get(column.name.lower())
        values: tuple[int | None, ...] = integer_domain
        if target is not None:
            name, position = target
            values = tuple(row[position] for row in fixture[name])
        domains.append((None, *values) if column.nullable else values)

    if any(not values for values in domains):
        return
    primary = primary_keys.get(table.name.lower())
    if primary is None:
        yield from _keyless_bags(tuple(domains), max_rows)
    else:
        yield from _keyed_bags(tuple(domains), primary[1], max_rows)


def _keyed_bags(domains: _Domains, key_position: int, max_rows: int) -> Iterator[tuple[Row, ...]]:
    key_values = domains[key_position]
    payload_domains = domains[:key_position] + domains[key_position + 1:]
    width = len(payload_domains)
    for size in range(1, min(max_rows, len(key_values)) + 1):
        for keys in combinations(key_values, size):
            for payloads in product(*payload_domains, repeat=size):
                rows = []
                for index, key in enumerate(keys):
                    payload = payloads[index * width:(index + 1) * width]
                    rows.append(payload[:key_position] + (key,) + payload[key_position:])
                yield tuple(rows)


def _keyless_bags(domains: _Domains, max_rows: int) -> Iterator[tuple[Row, ...]]:
    # Nondecreasing Cartesian row indices represent unordered bags. Decode
    # each index directly so wide tables never materialize the row space.
    largest = prod(map(len, domains)) - 1
    for size in range(1, max_rows + 1):
        indices = [0] * size
        while True:
            yield tuple(_row_at(index, domains) for index in indices)
            for position in range(size - 1, -1, -1):
                if indices[position] < largest:
                    indices[position:] = [indices[position] + 1] * (size - position)
                    break
            else:
                break


def _row_at(index: int, domains: _Domains) -> Row:
    row = []
    for values in reversed(domains):
        index, digit = divmod(index, len(values))
        row.append(values[digit])
    return tuple(reversed(row))
