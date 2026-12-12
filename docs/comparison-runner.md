# Single-fixture comparison

`compare_selects(schema, fixture, left_sql, right_sql, limits=SQLiteLimits())`
admits both SELECTs before opening SQLite, then takes and validates one
immutable fixture snapshot. It loads the snapshot once and runs both
SELECTs, left first, on the same connection in its read-only query phase.
Each query gets an authorizer allowlist derived from its own bindings.

The [SQLite adapter limits](sqlite-execution.md) apply to the comparison.
The pair shares one deadline, one SQLite progress budget, and one main
database page budget. Result row and cell limits apply to each observation.
The connection closes before the verdict is returned.

## Verdicts

| Verdict | Meaning |
|---|---|
| `COUNTEREXAMPLE_FOUND` | Both SELECTs ran and their column counts or row bags differ on this fixture. |
| `NO_COUNTEREXAMPLE_FOUND` | Both SELECTs ran and their observed results match on this fixture. This is a one-fixture finding. |
| `UNSUPPORTED` | One SELECT failed grammar admission or name binding. The diagnostic identifies the side. |
| `INVALID_FIXTURE` | The supplied fixture failed validation. |
| `INCONCLUSIVE` | A resource limit prevented completion. The diagnostic names the limit. |
| `EXECUTION_ERROR` | SQLite setup, execution, or observation validation failed. |

Both completed verdicts include `ComparisonEvidence` with the schema,
read-only fixture snapshot, query text, engine version, and both
observations. Duplicate rows and positional column order are significant.
Engine row order is ignored. Every incomplete verdict provides a
`ComparisonDiagnostic` with a stage and message. Only completed
comparisons provide evidence.

The runner accepts one caller-supplied fixture. Use
[bounded search](bounded-search.md) for a stream of fixtures.
Candidate generation and serialization into a
[version 1 witness artifact](witness-format.md) are separate milestones.
