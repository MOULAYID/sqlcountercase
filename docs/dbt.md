# Bounded dbt model regression checks

`sqlcountercase dbt-compare` compares the compiled SQL of one model across
two dbt manifest v12 artifacts. The baseline is the left query and the
candidate is the right query. SQLCountercase runs both over generated,
schema-valid fixtures in disposable SQLite databases. The check uses
the [usual comparison budgets and exit codes](cli.md).

## Compile a baseline and candidate

Use the same dbt target and variables when compiling two revisions of
your project, so the SQL difference reflects the intended change.
Use separate output locations and keep the baseline manifest as a CI
artifact. Compile the selected model on both sides. A parse-only
manifest lacks compiled SQL. Use a disposable target for compilation
when the project's dbt macros may query a database.
[dbt compile](https://docs.getdbt.com/reference/commands/compile)
· [dbt manifest v12 schema](https://schemas.getdbt.com/dbt/manifest/v12.json)

The bundled example uses an in-memory DuckDB dbt profile. It varies
one dbt variable to simulate a regression from `COUNT(*)` to
`COUNT(value)`. With dbt Core and dbt-duckdb installed, run from
the SQLCountercase repository root:

```sh
dbt --no-populate-cache --no-send-anonymous-usage-stats --log-path "$PWD/dist/d28-dbt/logs" compile --no-introspect --project-dir examples/dbt_regression --profiles-dir examples/dbt_regression --target-path "$PWD/dist/d28-dbt/baseline" --select count_observations --vars 'count_nulls: true'
dbt --no-populate-cache --no-send-anonymous-usage-stats --log-path "$PWD/dist/d28-dbt/logs" compile --no-introspect --project-dir examples/dbt_regression --profiles-dir examples/dbt_regression --target-path "$PWD/dist/d28-dbt/candidate" --select count_observations --vars 'count_nulls: false'
sqlcountercase dbt-compare --baseline-manifest dist/d28-dbt/baseline/manifest.json --candidate-manifest dist/d28-dbt/candidate/manifest.json --model model.regression.count_observations --schema examples/count_null.schema.json --max-fixtures 20 --timeout-seconds 5 --witness-out dist/d28-dbt/count.witness.json
sqlcountercase replay dist/d28-dbt/count.witness.json
```

The comparison exits 1 and saves a witness containing a NULL row.
Run replay separately when your shell or CI stops on nonzero exits.
Replay exits 0 when both observations are confirmed.

## Use in CI

Pass the full dbt node ID as `--model`. Both manifests must contain
that model as a compiled SQL node. Pass a SQLCountercase JSON fixture schema
for the model's input tables. The JSON report includes the model ID
and SHA-256 digests of the baseline and candidate manifests. For exit
1, retain the standalone witness and the JSON report for replay and review.
Exit 3 means the search was interrupted by a limit. Exit 2 reports
invalid inputs, unsupported SQL, or execution failures. Exit 0 means
the finite fixture stream was exhausted without finding a divergence.

Each UTF-8 manifest is limited to 32 MiB. The integration reads
`compiled_code` directly from the selected node. The
[MVP SELECT rules](../FORMAL_SPECIFICATION.md) still apply. In particular,
quoted or schema-qualified relations, CTEs, and warehouse-specific
functions can make compiled models unsupported. SQLCountercase does not
rewrite compiled SQL, run dbt or Jinja during the check, or contact the
warehouse. The result describes the supplied finite search over synthetic
inputs.

## Verification

The bundled model was compiled twice in a network-disabled Python
3.12 container with dbt Core 1.10.17, dbt-duckdb 1.10.0, and DuckDB
1.5.6. SQLCountercase found the NULL witness after two fixture comparisons
and replay confirmed counts of 1 and 0. The full SQLCountercase suite
passed all 580 tests, including live PostgreSQL parity.
