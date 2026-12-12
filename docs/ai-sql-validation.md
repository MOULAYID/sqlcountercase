# Validate AI-generated SQL against a reviewed baseline

Save the reviewed baseline SELECT, a typed synthetic fixture schema,
and the generated candidate as separate UTF-8 files. Keep the baseline
under review. It defines the expected behavior for this check.

When requesting a candidate, provide only the synthetic schema and
reference SELECT needed for the task. Ask for one SELECT in the
[supported SQL fragment](../FORMAL_SPECIFICATION.md). Use a raw SQL
file or save the response as a single `sql` code fence. Fenced mode
requires the entire response to be that one block. The validator
processes the saved input locally and works with output from any model.

## Find and confirm a regression

The [sample baseline](../examples/ai_sql_validation/baseline.sql)
uses `COUNT(value)`. The
[simulated generated response](../examples/ai_sql_validation/candidate.md)
uses `COUNT(*)`, which changes the result when a row contains NULL.
From the repository root in PowerShell:

```powershell
python -m pip install .
New-Item -ItemType Directory -Force dist | Out-Null
sqlcountercase validate-generated --schema examples/count_null.schema.json --baseline examples/ai_sql_validation/baseline.sql --candidate examples/ai_sql_validation/candidate.md --candidate-format fenced --max-fixtures 20 --timeout-seconds 2 --witness-out dist/generated-sql.witness.json
sqlcountercase replay dist/generated-sql.witness.json
```

The comparison exits 1 after two fixtures and writes a witness that
records counts of 0 and 1. Run replay separately when your shell
stops on nonzero exits. Replay exits 0 when both observations are
confirmed. Use a new witness path for subsequent comparison runs.

Review the witness fixture to see which input the candidate handles
differently. Run the same check on the
[revised candidate](../examples/ai_sql_validation/revised.sql):

```powershell
sqlcountercase validate-generated --schema examples/count_null.schema.json --baseline examples/ai_sql_validation/baseline.sql --candidate examples/ai_sql_validation/revised.sql --max-fixtures 20 --timeout-seconds 2
```

The revised candidate exits 0 after the finite fixture stream is
exhausted. That result describes only the inputs searched.

## Use the result as a review gate

Save stdout as JSON and retain any exported
[version 1 witness](witness-format.md) for review. The report's
`validation` object records SHA-256 digests of the input artifacts
and extracted candidate SQL, plus the SQLite version and requested
search settings. A divergent comparison also includes a replay
verdict from a separate disposable worker. Only confirmed witnesses
are included in the output or written to disk.

| Exit status | Meaning |
|---|---|
| 0 | Search exhausted its finite fixture set without a counterexample. |
| 1 | Counterexample found and replayed in a second local worker. |
| 2 | Invalid input, unsupported SQL, I/O or execution failure, or a replay mismatch. |
| 3 | A comparison or replay limit made validation inconclusive. |

Use the [local API bounds](api.md#compare-and-replay) for search
settings. Each SQL artifact is capped at 64 KiB, and the assembled
comparison request is capped at 256 KiB. Comparison and replay each
have a five-second worker deadline. The search timeout option
applies to comparison. Replay uses the default SQLite execution
limits and requires the witness's recorded SQLite version.

## Verification

D34 passed all 642 tests, including malformed artifacts, capped
searches, and failed replay confirmation. The installed wheel
confirmed the sample regression and replayed the exported witness.
The revised candidate exhausted its fixture stream, and the source
distribution includes the three example artifacts.
