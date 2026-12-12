"""Sparse, constraint-aware fixtures for common SQL edge cases."""

from collections.abc import Iterator

from ._values import Fixture
from .schema import Schema, _tables_in_load_order


def generate_edge_fixtures(schema: Schema) -> Iterator[Fixture]:
    """Yield deterministic NULL, duplicate, and join probes for the schema."""
    if type(schema) is not Schema:
        raise ValueError("edge fixture generation requires a Schema declaration")
    return _distinct_candidates(schema)


def _distinct_candidates(schema: Schema) -> Iterator[Fixture]:
    seen = set()
    for fixture in _candidates(schema):
        bags = tuple(fixture.values())
        if bags not in seen:
            seen.add(bags)
            yield fixture


def _candidates(schema: Schema) -> Iterator[Fixture]:
    reversed_load_order = tuple(reversed(_tables_in_load_order(schema)))
    declared_names = {table.name.lower(): table.name for table in schema.tables}
    primary_columns: dict[str, int | None] = {}
    foreign_columns: dict[str, dict[int, str]] = {}
    for table in schema.tables:
        positions = {column.name.lower(): index for index, column in enumerate(table.columns)}
        primary_columns[table.name] = (
            positions[table.primary_key.lower()] if table.primary_key is not None else None
        )
        foreign_columns[table.name] = {
            positions[key.column.lower()]: declared_names[key.references_table.lower()]
            for key in table.foreign_keys
        }

    def build(
        seeds: dict[str, tuple[int, ...]],
        *,
        null_table: str | None = None,
        null_columns: frozenset[int] = frozenset(),
        shifted_table: str | None = None,
    ) -> Fixture:
        slots = {table.name: set(seeds.get(table.name, ())) for table in schema.tables}
        # A required key always moves toward an ancestor. Reverse load
        # order closes all dependencies before any rows are rendered.
        for table in reversed_load_order:
            requested = slots[table.name]
            if not requested:
                continue
            masked = null_columns if table.name == null_table else ()
            for index, parent in foreign_columns[table.name].items():
                if index in masked:
                    continue
                if index == primary_columns[table.name]:
                    slots[parent].update(requested)
                else:
                    slots[parent].add(0)

        fixture: Fixture = {}
        for table in schema.tables:
            requested = slots[table.name]
            if not requested:
                fixture[table.name] = ()
                continue
            primary = primary_columns[table.name]
            masked = null_columns if table.name == null_table else ()
            payload = int(table.name == shifted_table)
            cells = []
            for index in range(len(table.columns)):
                if index in masked:
                    cells.append(None)
                elif index in foreign_columns[table.name]:
                    cells.append(0)
                else:
                    cells.append(payload)
            base = tuple(cells)
            if primary is None:
                fixture[table.name] = (base,) * len(requested)
            else:
                fixture[table.name] = tuple(
                    base[:primary] + (key,) + base[primary + 1:]
                    for key in sorted(requested)
                )
        return fixture

    yield build({})
    dense = {table.name: (0,) for table in schema.tables}
    yield build(dense)
    for table in schema.tables:
        name = table.name
        nullable = frozenset(index for index, column in enumerate(table.columns) if column.nullable)
        yield build({name: (0,)})
        for index in sorted(nullable):
            yield build({name: (0,)}, null_table=name, null_columns=frozenset({index}))
        yield build({name: (0, 1)})
        if nullable:
            yield build({name: (0, 1)}, null_table=name, null_columns=nullable)
        for index, parent in foreign_columns[name].items():
            children = (0,) if index == primary_columns[name] else (0, 1)
            yield build({parent: (0, 1), name: children})
        if len(schema.tables) > 1:
            yield build({**dense, name: (1,)}, shifted_table=name)
