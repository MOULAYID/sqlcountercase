# SQLCountercase Python API

Install the project from the repository root with `python -m pip install .`. Python code imports the compatibility module `queryproof`.

- `observation_fixtures(max_rows=2)` iterates canonical one-column bags of
  NULL, −1, 0 and 1, starting with the empty fixture. Bounds are 0 through 4.
- `same_bag(left, right, *, left_arity, right_arity)` compares bounded streams
  of integer/NULL tuples as unordered bags, preserving multiplicities and
  column position. Invalid rows or arities raise `ValueError`.

## Declare a schema

```python
from queryproof import Column, ForeignKey, Schema, Table, validate_fixture

parent = Table(
    "parent",
    (Column("id", nullable=False),),
    primary_key="id",
)
child = Table(
    "child",
    (Column("id", nullable=False), Column("parent_id", nullable=True)),
    primary_key="id",
    foreign_keys=(ForeignKey(column="parent_id", references_table="parent"),),
)
schema = Schema((parent, child))
validate_fixture(schema, {"parent": [(1,)], "child": [(10, 1), (11, None)]})
```

`ColumnType.INTEGER` is the default column type. Set `nullable` explicitly.
Pass tuples for tables, columns, and foreign keys. The declarations are
immutable, preserve table and column order, and resolve key names
case-insensitively. A foreign key targets the named table's primary key.
Invalid declarations raise `ValueError`.

`validate_fixture(schema, fixture)` returns `None` on success and raises
`ValueError` on the first invalid declaration match or row. Supply one
list or tuple of positional row tuples per declared table, with exact
table-name spelling and explicit empty bags. Cells must be signed 64-bit
Python integers or `None` where nullable. Primary keys must be unique, and
each non-NULL foreign key must match a parent key anywhere in the fixture.
The function validates in memory and preserves the supplied rows.

## Admit and bind a SELECT

```python
from queryproof import admit_select

query = admit_select(
    "SELECT c.id FROM child AS c JOIN parent AS p ON c.parent_id = p.id",
    schema,
)
assert query.arity == 1
assert query.columns[0].column.name == "id"
```

`admit_select(sql, schema)` checks the MVP grammar and resolves references
without opening a database. The result contains the original SQL, projected
arity, visible sources, and one binding per column occurrence in SQL order.
Unsupported syntax and names raise `UnsupportedSelect`, a `ValueError`
subclass. Use qualified column names in joins whenever multiple sources
declare the same name.

## Execute a read-only SELECT

```python
from queryproof import SQLiteLimits, execute_sqlite

result = execute_sqlite(
    schema,
    {"parent": [(1,)], "child": [(10, 1), (11, None)]},
    "SELECT COUNT(*), COUNT(parent_id) FROM child",
    limits=SQLiteLimits(max_result_rows=1),
)
assert result.arity == 2
assert result.rows == ((2, 1),)
```

Each call uses a fresh in-memory database and returns the complete observation.
See the [SQLite adapter contract](sqlite-execution.md) for limit defaults
and errors.

For independent fixture observations, see the
[PostgreSQL adapter guide](postgres.md) and the
[DuckDB adapter guide](duckdb.md).

## Compare two SELECTs

```python
from queryproof import ComparisonVerdict, compare_selects

comparison = compare_selects(
    schema,
    {"parent": [(1,)], "child": [(10, 1), (11, None)]},
    "SELECT COUNT(*) FROM child",
    "SELECT COUNT(parent_id) FROM child",
)
assert comparison.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
```

Both SELECTs run against one read-only fixture snapshot. A matching result
means the queries agree on that fixture. See the [runner contract](comparison-runner.md)
for verdicts, evidence, and resource limits.

## Search multiple fixtures

```python
from queryproof import SearchBudget, search_fixtures

search = search_fixtures(
    schema,
    [
        {"parent": [(1,)], "child": [(10, 1)]},
        {"parent": [(1,)], "child": [(10, None)]},
    ],
    "SELECT COUNT(*) FROM child",
    "SELECT COUNT(parent_id) FROM child",
    budget=SearchBudget(max_fixtures=2, timeout_seconds=5),
)
assert search.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
assert search.fixtures_checked == 2
```

An exhausted matching fixture stream yields `NO_COUNTEREXAMPLE_FOUND`.
A budget hit before completion yields `INCONCLUSIVE`. See the
[search contract](bounded-search.md) for exact boundary behavior.

## Generate fixtures from a schema

```python
from queryproof import generate_fixtures

candidates = generate_fixtures(schema, max_rows_per_table=1, integer_domain=(0, 1))
assert next(candidates) == {"parent": (), "child": ()}
```

Pass the iterator to `search_fixtures` to check a query pair. Generation
respects nullability and primary and foreign keys, including keys that
are also foreign keys. See the [generation contract](fixture-generation.md)
for enumeration order and coverage.

For a smaller stream of NULL, duplicate, and join probes, substitute
`generate_edge_fixtures(schema)` for `generate_fixtures(schema)` when
calling `search_fixtures`. [Targeted fixture shapes](fixture-generation.md#targeted-edge-fixtures)

## Minimize a counterexample

```python
from queryproof import minimize_fixture

reduced = minimize_fixture(
    schema,
    {"parent": [(1,), (2,)], "child": [(10, 1), (11, None)]},
    "SELECT COUNT(*) FROM child",
    "SELECT COUNT(parent_id) FROM child",
)
assert reduced.locally_minimal
assert reduced.evidence.fixture["child"] == ((11, None),)
```

The reducer removes rows and their foreign-key dependents, then checks
that both queries still differ on the smaller fixture. See the
[minimization contract](fixture-minimization.md) for its guarantee and budgets.

## Serialize and replay a witness

```python
from queryproof import ReplayVerdict, dumps_witness, loads_witness, replay_witness

assert comparison.evidence is not None
document = dumps_witness(comparison.evidence)
witness = loads_witness(document)
replay = replay_witness(witness)
assert replay.verdict is ReplayVerdict.CONFIRMED
```

Replay requires the recorded SQLite version and checks each result against
its own recorded observation. See the [witness SDK contract](witness-format.md)
for the byte limit, error types, and mismatch details.
