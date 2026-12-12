# SQLCountercase command line

Use Python 3.11 or later. Follow the [quickstart](../README.md#find-and-replay-a-sql-regression)
to install the published release wheel from GitHub. To install from a source
checkout, run these commands from the repository root.

```sh
python -m pip install .
sqlcountercase --help
```

`python -m queryproof` accepts the same arguments as the installed command.
The [contributor guide](../CONTRIBUTING.md#ci-and-clean-install-checks)
shows how to test the installed command from a freshly built wheel.

## Compare two SELECTs

```sh
sqlcountercase compare --schema examples/count_null.schema.json --left "SELECT COUNT(*) FROM observations" --right "SELECT COUNT(value) FROM observations" --witness-out count-null.witness.json
```

`--left` and `--right` take SQL text in the
[MVP SELECT fragment](../FORMAL_SPECIFICATION.md). The UTF-8 `--schema`
file uses the same declaration as the `schema` object in a
[version 1 witness](witness-format.md). Each table declares its name,
ordered integer columns and their nullability, `primary_key` as a
column name or `null`, and `foreign_keys` as an array. A foreign key
contains `column` and `references_table` and targets that table's primary
key. See the [example schema](../examples/count_null.schema.json).
Schema files are limited to 1 MiB.

Compare enumerates key-valid fixtures deterministically in the chosen
finite domain. It starts with empty tables and automatically includes
NULL in nullable columns. Each fixture is evaluated on a disposable
SQLite database, comparing positional column arity and unordered result
bags. The first divergence produces a version 1 witness both in the
JSON result's `witness` member and, if requested, in a new
`--witness-out` file. An existing output file causes an I/O error.
Only comparisons that find a divergence write a witness file.

| Option | Default | Effect |
|---|---:|---|
| `--max-fixtures` | 100 | Maximum number of fixture comparisons. |
| `--timeout-seconds` | 10 | Cooperative timeout for the whole search. The SQLite adapter also applies its default two-second per-fixture timeout and other [execution limits](sqlite-execution.md). |
| `--max-rows-per-table` | 2 | Maximum number of rows in each generated table. Zero enumerates only the empty fixture. |
| `--integer-domain` | `-1,0,1` | Ordered, distinct signed 64-bit integers. Use `--integer-domain=-1,0,1,7` to include 7. |

`NO_COUNTEREXAMPLE_FOUND` means the finite fixture stream was exhausted.
`INCONCLUSIVE` means a resource limit interrupted the search. Neither
outcome establishes SQL equivalence.

## Compare a compiled dbt model

`sqlcountercase dbt-compare` reads one compiled SQL model from baseline and
candidate dbt v12 manifests and applies the same budget flags, witness
format, and exit codes as `compare`. See the [dbt guide](dbt.md) for a
runnable compilation example and CI usage.

## Validate generated SQL

`sqlcountercase validate-generated` reads a reviewed baseline SQL file and
a generated candidate artifact. It automatically confirms any witness
in a second worker before returning or exporting it. See the
[generated SQL workflow](ai-sql-validation.md) for artifact formats,
worker limits, and exit statuses.

## Replay a witness

```sh
sqlcountercase replay count-null.witness.json
```

Replay reads a version 1 witness of up to 8 MiB and runs both admitted
queries over the recorded fixture. It requires the exact recorded
SQLite version and checks each result independently against its recorded
arity and row bag. An observation mismatch reports the affected sides.
`--timeout-seconds` defaults to 2 for replay.

## Output and process status

Use `sqlcountercase serve --port 8765` for the [browser playground](playground.md)
and [loopback API](api.md).
Use `sqlcountercase mcp` for the [local stdio MCP server](mcp.md).

Accepted invocations print one JSON object to stdout. The `compare`
result includes `verdict` and `fixtures_checked` for searches, plus a
diagnostic or witness when applicable. Replay includes `verdict`,
`message`, `side`, `mismatched_sides`, and `limit`. Invalid inputs
and file I/O errors return a verdict and message. Argument syntax errors
use argparse's standard stderr output.

| Exit status | Compare | Replay |
|---|---|---|
| 0 | Finite fixture stream exhausted with no counterexample. | Both observations confirmed. |
| 1 | Counterexample found. | One or both observations differ. |
| 2 | Invalid input, unsupported SQL, file I/O, or execution error. | Invalid or unsupported witness, SQLite version mismatch, unsupported SQL, file I/O, or execution error. |
| 3 | Resource limit interrupted the search. | Resource limit prevented confirmation. |
