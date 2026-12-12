# Constraint-aware fixture minimization

`minimize_fixture(schema, fixture, left_sql, right_sql, *, budget, limits)`
admits the queries and confirms their divergence on the supplied fixture.
It then tries deleting all rows, followed by deterministic chunks and
individual rows in schema and row order. Every accepted deletion is
confirmed by running both SELECTs on one fresh, read-only snapshot.

A deletion identifies row occurrences, so duplicates remain independent.
Removing a parent row also removes every row that references its key,
including transitive dependents. NULL foreign keys create no dependency.
Removing rows preserves primary-key uniqueness and leaves surviving cell
values and row order unchanged. The reducer accepts a candidate whenever
the observations still differ by arity or bag, even if the specific results
have changed.

After a successful deletion the reducer restarts from the smaller fixture.
`locally_minimal` means every single-row deletion with its dependent
rows was checked on the final fixture. Larger coordinated deletions or
changed cell values can yield smaller witnesses.

## Results and budgets

- `COUNTEREXAMPLE_FOUND` means the deletion checks finished with a
  locally minimal witness. `NO_COUNTEREXAMPLE_FOUND` means the original
  fixture produced matching observations.
- Invalid fixtures, unsupported queries, engine errors, and resource limits
  use the structured comparison verdicts. If a later trial is interrupted
  or fails, `evidence` retains the last confirmed witness and
  `locally_minimal` is false.
- `SearchBudget.max_fixtures` caps attempted comparisons, including
  the initial confirmation. `trials` reports those attempts.
  `SearchBudget.timeout_seconds` is a cooperative budget shared across
  all trials. Its diagnostic name is `minimization_timeout_seconds`.
  The [SQLite limits](sqlite-execution.md) also apply per trial.

The [result evidence](comparison-runner.md) contains the reduced fixture
and its actual observations. It can be passed back to the Python comparison
runner for an independent check.
