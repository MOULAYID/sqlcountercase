# Bounded fixture search

`search_fixtures(schema, fixtures, left_sql, right_sql, *, budget, limits)`
admits the query pair once and compares each supplied fixture in iteration
order. It returns the first counterexample, including its complete
[comparison evidence](comparison-runner.md).

## Budgets

- `SearchBudget(max_fixtures=100, timeout_seconds=10.0)` sets the maximum
  number of fixture comparisons and cooperative wall-clock time for the
  entire call. The time budget includes admission, pulling fixtures, and
  execution. A fixture pull already in progress runs until the producer
  returns control.
- `SQLiteLimits` sets the [limits for each comparison](sqlite-execution.md).
  Each fixture uses a fresh SQLite database. Its pair deadline is capped
  by the whole-search deadline.
- At the fixture count cap, the runner requests at most one additional
  item to distinguish exhaustion from a longer stream. It discards that
  item without validating or executing it. A witness, an error, or a time
  limit stops the search without requesting a lookahead item.

## Results

| Verdict | Meaning for search |
|---|---|
| `COUNTEREXAMPLE_FOUND` | A completed comparison found different observations. Evidence contains that fixture and both results. |
| `NO_COUNTEREXAMPLE_FOUND` | The source ended and every supplied fixture was compared successfully, including an empty source. |
| `INCONCLUSIVE` | A search or SQLite comparison budget prevented completion. The diagnostic names the limit. |
| `UNSUPPORTED` | The left or right SELECT failed admission. No fixtures were consumed. |
| `INVALID_FIXTURE` | A fixture failed validation. |
| `EXECUTION_ERROR` | SQLite or the fixture producer failed. |

`fixtures_checked` counts completed comparisons, including a witness.
It excludes the lookahead item and a candidate whose comparison failed.
Search-level limit diagnostics use `max_fixtures` and
`search_timeout_seconds`. A timeout configured through `SQLiteLimits`
uses `timeout_seconds`. Success at the fixture count boundary requires
observing source exhaustion before the deadline.

Completed search describes the supplied stream. A finite collection of
matching observations supplies no claim of unbounded SQL equivalence.
Fixture generation and witness serialization are separate interfaces.
