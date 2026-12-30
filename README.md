# SQLCountercase

## Explore the workflow

- [CLI reference](docs/cli.md) covers comparison and replay.
- [Search budgets and results](docs/bounded-search.md) explains what a search can establish.
- [Known limitations](KNOWN_LIMITATIONS.md) records execution and coverage boundaries. A counterexample shows a difference; a bounded search without a witness only describes that search.

Find a tiny database that makes two SQL queries return different results.

SQLCountercase checks SQL refactors, dbt models, and generated queries
against a baseline. It searches synthetic fixtures and saves any
counterexample as a replayable witness. The CLI runs locally with SQLite
and requires no account.

[![CI](https://github.com/MOULAYID/sqlcountercase/actions/workflows/ci.yml/badge.svg)](https://github.com/MOULAYID/sqlcountercase/actions/workflows/ci.yml)
[![PyPI prerelease](https://img.shields.io/pypi/v/sqlcountercase?include_prereleases)](https://pypi.org/project/sqlcountercase/)
[![Release publishing](https://github.com/MOULAYID/sqlcountercase/actions/workflows/release-candidate.yml/badge.svg)](https://github.com/MOULAYID/sqlcountercase/actions/workflows/release-candidate.yml)

## Find and replay a SQL regression

Use Python 3.11 or later. [SQLCountercase 0.1.0rc3 is available on PyPI](https://pypi.org/project/sqlcountercase/0.1.0rc3/) via [verified Trusted Publishing](https://github.com/MOULAYID/sqlcountercase/actions/runs/52861911700). The matching [GitHub prerelease](https://github.com/MOULAYID/sqlcountercase/releases/tag/v0.1.0rc3) also provides the same wheel, source archive and SHA-256 checksums. Download the matching rc3 demo schema into your working directory.

```sh
python -m pip install sqlcountercase==0.1.0rc3
curl -fsSLo count_null.schema.json https://raw.githubusercontent.com/MOULAYID/sqlcountercase/v0.1.0rc3/examples/count_null.schema.json
sqlcountercase compare --schema count_null.schema.json --left "SELECT COUNT(*) FROM observations" --right "SELECT COUNT(value) FROM observations" --witness-out count-null.witness.json
sqlcountercase replay count-null.witness.json
```

The commands print JSON. Here are the relevant results in abbreviated form:

```text
compare: COUNTEREXAMPLE_FOUND
  observations.value: NULL
  COUNT(*):           1
  COUNT(value):       0
replay: CONFIRMED
```

The comparison exits with status 1 when it finds a counterexample. Run
replay as a separate command if your shell stops on nonzero exits.
Replay exits with status 0 on confirmation. A bounded search without a
witness leaves equivalence unresolved. Python imports and the legacy
CLI still use `queryproof` for compatibility.

## Use it in your workflow

- [CLI and search budgets](docs/cli.md)
- [GitHub Actions and Docker](docs/integrations.md)
- [Python API](docs/python-api.md) and [supported SQL](FORMAL_SPECIFICATION.md)
- [dbt](docs/dbt.md), [generated SQL](docs/ai-sql-validation.md), [MCP](docs/mcp.md), [VS Code](docs/vscode.md), and [Jupyter](docs/jupyter.md)

## Benchmark and contributions

Explore the [17 synthetic SQL cases](benchmarks/corpus/cases-v2.json),
the [raw resource results](benchmarks/corpus/resource-v2-results.json),
and the [known limitations](KNOWN_LIMITATIONS.md). If a supported SQL
refactor surprises you, [open an issue](https://github.com/MOULAYID/sqlcountercase/issues)
with a synthetic schema and both queries.

[Contributing](CONTRIBUTING.md) · [Apache-2.0 license](LICENSE)
