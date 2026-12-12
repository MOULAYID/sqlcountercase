# SQLCountercase

Find a tiny database that makes two SQL queries return different results.

SQLCountercase checks SQL refactors, dbt models, and generated queries
against a baseline. It searches synthetic fixtures and saves any
counterexample as a replayable witness. The CLI runs locally with SQLite
and requires no account.

[![CI](https://github.com/MOULAYID/sqlcountercase/actions/workflows/ci.yml/badge.svg)](https://github.com/MOULAYID/sqlcountercase/actions/workflows/ci.yml)

## Find and replay a SQL regression

Clone this repository and run from its root with Python 3.11 or later:

```sh
python -m pip install .
sqlcountercase compare --schema examples/count_null.schema.json --left "SELECT COUNT(*) FROM observations" --right "SELECT COUNT(value) FROM observations" --witness-out count-null.witness.json
sqlcountercase replay count-null.witness.json
```

The generated table has one row with a NULL value. The baseline returns
`[[1]]` and the candidate returns `[[0]]`. The comparison exits with
status 1 when it finds a counterexample. Replay verifies the saved
witness and exits with status 0 when confirmed.

Search is bounded and covers an explicit SELECT fragment. A run that
finds no witness leaves equivalence unresolved. See the [CLI guide](docs/cli.md)
for budgets, scope and exit codes. The Python import and legacy CLI
remain `queryproof` for compatibility.

See the [integration guide](docs/integrations.md) for running the CLI in
Docker or from a GitHub Actions workflow.
Use [`dbt-compare`](docs/dbt.md) to check a dbt model from two compiled manifests.
Use [`queryproof serve`](docs/playground.md) to run comparisons and
replay witnesses in the local browser playground.
Use [`queryproof mcp`](docs/mcp.md) to expose the same operations to a
local MCP client over stdio.
Use the [VS Code extension](docs/vscode.md) to check SQL selections and
replay witnesses from the editor.
Use the [Jupyter notebook](docs/jupyter.md) to explore a bounded
comparison and replay its witness in Python.
Use [`queryproof validate-generated`](docs/ai-sql-validation.md) to
check an AI-generated candidate against reviewed SQL and confirm any witness.

## Python API

- `observation_fixtures(max_rows=2)` iterates canonical one-column bags of
  NULL, −1, 0 and 1, starting with the empty fixture. Bounds are 0 through 4.
- `same_bag(left, right, *, left_arity, right_arity)` compares bounded streams
  of integer/NULL tuples as unordered bags, preserving multiplicities and
  column position. Invalid rows or arities raise `ValueError`.

### Declare a schema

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

### Admit and bind a SELECT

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

### Execute a read-only SELECT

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
See the [SQLite adapter contract](docs/sqlite-execution.md) for limit defaults
and errors.

For independent fixture observations, see the
[PostgreSQL adapter guide](docs/postgres.md) and the
[DuckDB adapter guide](docs/duckdb.md).

### Compare two SELECTs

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
means the queries agree on that fixture. See the [runner contract](docs/comparison-runner.md)
for verdicts, evidence, and resource limits.

### Search multiple fixtures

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
[search contract](docs/bounded-search.md) for exact boundary behavior.

### Generate fixtures from a schema

```python
from queryproof import generate_fixtures

candidates = generate_fixtures(schema, max_rows_per_table=1, integer_domain=(0, 1))
assert next(candidates) == {"parent": (), "child": ()}
```

Pass the iterator to `search_fixtures` to check a query pair. Generation
respects nullability and primary and foreign keys, including keys that
are also foreign keys. See the [generation contract](docs/fixture-generation.md)
for enumeration order and coverage.

For a smaller stream of NULL, duplicate, and join probes, substitute
`generate_edge_fixtures(schema)` for `generate_fixtures(schema)` when
calling `search_fixtures`. [Targeted fixture shapes](docs/fixture-generation.md#targeted-edge-fixtures)

### Minimize a counterexample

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
[minimization contract](docs/fixture-minimization.md) for its guarantee and budgets.

### Serialize and replay a witness

```python
from queryproof import ReplayVerdict, dumps_witness, loads_witness, replay_witness

assert comparison.evidence is not None
document = dumps_witness(comparison.evidence)
witness = loads_witness(document)
replay = replay_witness(witness)
assert replay.verdict is ReplayVerdict.CONFIRMED
```

Replay requires the recorded SQLite version and checks each result against
its own recorded observation. See the [witness SDK contract](docs/witness-format.md)
for the byte limit, error types, and mismatch details.

## Benchmark and contributions

The [synthetic corpus](benchmarks/corpus/cases-v2.json) has 17 labeled
query pairs. The recorded resource matrix has 153 samples with independently
replayed witnesses. See the [raw results](benchmarks/corpus/resource-v2-results.json).
From a checkout, install the test dependencies and verify the corpus:

```sh
python -m pip install ".[test]"
python -m pytest -q tests/test_benchmark_corpus.py tests/test_corpus_oracles.py tests/test_corpus_measurements.py
```

See the [formal contract](FORMAL_SPECIFICATION.md), [known limitations](KNOWN_LIMITATIONS.md),
and [contribution guide](CONTRIBUTING.md). If a supported SQL refactor
surprises you, open an issue with a synthetic schema and both queries.
SQLCountercase is licensed under [Apache-2.0](LICENSE).
