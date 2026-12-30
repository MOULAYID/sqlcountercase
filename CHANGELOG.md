# Changelog

## 0.1.0rc3 · release candidate

- Includes six commits since rc2 covering container dependency/security floors, schema-file input validation for the VS Code integration, documentation, and dependency auditing.
- Adds a gated GitHub prerelease build with clean-wheel smoke verification and SHA-256 checksums. PyPI publication is separate and requires an authorized publisher.

## 0.1.0rc2 · 2026-12-12

- Shortened the quickstart and showed the one-row SQL counterexample
  and replay result.
- Added a standalone GitHub Actions example pinned to the public
  SQLCountercase repository.
- Unified the public documentation and moved detailed Python API
  examples into a separate guide.

## 0.1.0rc1 · 2026-12-11

- Prepared the first release candidate with a source distribution
  containing the examples, benchmark fixtures, and tests.

- Added CI dependency consistency and known-advisory checks for clean
  runtime and build/test Python environments, and documented the signed
  build provenance plan.

- Added a non-root Docker image, a reusable GitHub Action for bounded
  SQL comparison and witness replay, and integration smoke checks.

- Added a GitHub Actions matrix for Python 3.11–3.14 on Linux, Windows
  and macOS, with a clean wheel install and CLI witness round trip in
  every job.

- Added the installed `queryproof` command and `python -m queryproof`
  for bounded comparison, witness export, and version 1 replay.

- Reran the pinned benchmark suite on all 17 corpus v2 cases and checked
  the recorded results against corpus v1, with independent witness replay.

- Added a version 2 corpus case for the surviving literal-exclusion
  mutation. The augmented fixture pool now detects all 13 known
  inequivalent edits in the existing panel.

- Added deterministic SQL mutation testing over the eight equivalent
  corpus seeds, with detection rates for authored and augmented fixtures
  and independent SQLite replay of witnesses.

- Measured corpus coverage, wall time, CPU time, and peak container
  memory across SQLCountercase, ParSEval, and sqleq, with recorded trials and
  offline validation tests.

- Added pinned ParSEval and sqleq runs for the 16-case corpus, with
  independent SQLite witness replay and per-case evidence.

- Added direct SQLite and DuckDB oracle runs for the 16-case corpus,
  with recorded observations and validation tests.

- Added a versioned, hand-labeled SQLite benchmark corpus with provenance,
  licensing, and executable validation tests.

- Added the version 1 witness serialization and replay SDK with strict JSON
  validation, exact SQLite version checks, and per-side mismatch reporting.

- Added bounded fixture minimization with transitive foreign-key-aware
  row deletion and SQLite confirmation of each accepted reduction.

- Added targeted NULL, duplicate-row, and join fixture probes for bounded search.

- Added deterministic fixture generation for typed schemas with nullable
  columns, primary keys, and foreign keys.

- Added bounded search over caller-supplied fixtures with count and
  wall-clock budgets and distinct completion and interruption verdicts.

- Added single-fixture SELECT comparison with structured verdicts, complete
  evidence for successful comparisons, and diagnostics for incomplete ones.

- Added disposable read-only SQLite execution with fixture, result, page,
  VM instruction, and wall-clock limits.

- Added bounded MVP SELECT admission and table and column name binding
  against the typed schema.

- Added in-memory fixture validation for whole-schema coverage, row shapes,
  nullable signed integers, primary key uniqueness, and foreign key membership.

- Added immutable Python schema declarations for INTEGER columns,
  nullability, and single-column primary and foreign keys.

- Validated shared witnesses independently on SQLite and DuckDB and documented
  their integer width and NULL primary-key differences.

- Defined version 1 witness JSON and replay outcomes. Added a machine-readable
  schema, example artifact, and wire-format and SQLite observation tests.

- Specified MVP SELECT admission and schema validity, with SQLite cases for
  NULL, primary and foreign keys, joins, and bag semantics.

- Added the initial research, architecture and formal result contract.
- Added canonical finite fixtures, unordered nullable-integer bag comparison,
  and a reproducible SQLite COUNT example.
- Added an independent Cartesian fixture oracle and SQLite and DuckDB tests.
