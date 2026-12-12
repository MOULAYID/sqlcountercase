# SQLCountercase witness format · version 1

A witness contains one concrete fixture and two different observations from
the [MVP SQLite SELECT fragment](../FORMAL_SPECIFICATION.md). It can check a
specific regression without rerunning search. A confirmed witness refutes
equivalence for its declared schema and engine.

## Python SDK

- `dumps_witness(evidence)` encodes a completed divergent
  `ComparisonEvidence` as compact JSON text. Evidence can come from
  comparison, bounded search, or minimization. A loaded `Witness` can
  also be re-encoded.
- `loads_witness(document)` accepts JSON text or UTF-8 bytes and returns a
  `Witness` with immutable recorded inputs and observations under
  `expected`. It validates structure, schema, fixture and recorded
  divergence without executing SQL.
- `replay_witness(document, *, limits=SQLiteLimits())` accepts text, bytes,
  or a loaded `Witness`. It admits the queries, checks the exact SQLite
  version, and executes both on the same disposable fixture through the
  [local read-only adapter](sqlite-execution.md). `actual` contains both
  observations when execution completes. `mismatched_sides` identifies
  which recorded observations differed.

The JSON input and output functions default to an 8 MiB UTF-8 byte limit,
configurable with `max_bytes`. The reader rejects invalid data with
`WitnessError`, unsupported versions with `UnsupportedWitnessVersion`,
and oversized input with `WitnessSizeExceeded`. Replay returns a
structured verdict for each case. Passing a loaded `Witness` reuses the
parsed data. The SQLite execution limits apply separately.

## Wire format

The artifact is one UTF-8 JSON object with no BOM or duplicate object member
names. `format` is `queryproof.witness` and `version` is the string `"1"`.
Consumers first identify the format and version, then apply the closed
[version 1 JSON Schema](witness-v1.schema.json) and the semantic rules below.
A future shape or semantics change requires a new version. Version 1 has no
extension fields. Object member order does not affect interpretation.
[JSON specification](https://www.rfc-editor.org/rfc/rfc8259)

| Member | Meaning |
|---|---|
| `engine` | `name` is `sqlite` and `version` is the exact runtime SQLite version from `sqlite_version()`. |
| `schema.tables` | Array of table declarations. Each has a name, an ordered array of INTEGER columns with a Boolean `nullable` flag, a nullable `primary_key` column name, and a `foreign_keys` array. Each foreign key gives its child `column` and the parent `references_table`; it always targets that table's primary key. |
| `fixture` | Object keyed by exact declared table name, with one row array per table. Empty tables use `[]`. Each row is positional in declared column order. |
| `queries.left`, `queries.right` | Each has its original `sql` string and an `expected` observation with positive integer `arity` and positional `rows`. Arity must be present even for zero rows. |

An INTEGER cell is a string in canonical base-10 form, such as `"0"`,
`"-1"` or `"9223372036854775807"`. The range is −2⁶³ through 2⁶³−1.
The only other cell is JSON `null`. Integers are encoded as strings so
readers using binary64 JSON numbers can preserve the full signed range.
Native JSON numbers, leading zeroes, explicit plus signs and negative zero
are rejected as cells. Arity is a JSON integer token and is bounded by the
maximum interoperable exact JSON integer, 2⁵³−1. Practical resource limits
are enforced separately.

The JSON Schema checks shape and cell spelling. Admission also checks
integer range, exact fixture coverage, all schema and key constraints,
row widths, and that the recorded observations differ by arity or bag.
Identical rows may occur multiple times. Column order within rows matters.
Fixture row order and expected result row order do not affect identity.
The artifact contains no executable setup SQL, search seed, or claim that
the fixture is minimal.

## Replay contract

1. Apply input size limits, decode strict JSON, and select the supported
   version. Validate shape and semantics. Admit and bind each stored query
   against the declared schema using the MVP SELECT contract.
2. Verify engine name and exact version. A configuration that cannot meet
   the required engine identity cannot confirm this artifact. Matching
   versions are a prerequisite; reproducing the observations is the check.
3. Use a fresh, isolated database. Generate DDL from the validated schema,
   enable and verify foreign-key enforcement, and load the fixture
   parent-first with bound parameters. Observe both read-only queries over
   the same fixture within configured resource limits. Derive arity from
   actual result metadata before fetching rows. Preserve duplicates and
   compare integer/NULL observations using the formal bag semantics.
4. Confirm only if each observed arity and bag equals its corresponding
   recorded observation. A different divergence, swapped results, changed
   multiplicity, or convergence yields an observation mismatch. Report
   the actual observations on a mismatch. Do not repair or rewrite the
   original artifact during replay.

| Replay outcome | Condition |
|---|---|
| `CONFIRMED` | Both recorded observations are reproduced. Their validated difference is the witness. |
| `INVALID_WITNESS` | Malformed JSON or envelope, invalid shape/schema/fixture, or malformed or equal recorded observations. |
| `UNSUPPORTED_VERSION` | Correct format and version field type, but no reader for that version. |
| `UNSUPPORTED_QUERY` | Stored SQL fails MVP grammar or binding. |
| `ENGINE_MISMATCH` | The replay engine cannot match the recorded SQLite version. |
| `OBSERVATION_MISMATCH` | Both executions completed, but at least one valid observation differs from its record. |
| `EXECUTION_ERROR` | Setup or SQL execution fails, or the engine produces an observation outside the supported result domain. |
| `INCONCLUSIVE` | A resource limit or cancellation prevents completion. |

Local replay uses grammar admission, read-only SQLite controls, and the
adapter's in-process resource limits. A hosted replay service requires
separate worker isolation and OS-enforced CPU and memory budgets.

See the [example witness](../examples/count_null.witness.json).
