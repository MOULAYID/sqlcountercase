# Known limitations

- The SQL example uses two fixed COUNT queries and a single nullable integer
  column. The execution adapter supports SQLite's admitted MVP fragment.
  General queries and time and decimal semantics remain planned.
- The SQLite adapter bounds fixture and result size, main database pages,
  approximate instructions, and cooperative wall time. The loopback API
  adds a separate worker process, a hard worker timeout, and Linux
  address-space and CPU limits. Public hosting isolation remains pending.
- The schema model supports INTEGER columns, explicit nullability,
  single-column primary keys and acyclic foreign keys to primary keys.
- Fixture validation accepts in-memory bags of tuple rows. Resource
  limits for uploaded or streamed fixtures belong to the future runner.
- Bounded search consumes fixtures in order. The wall-clock budget is
  cooperative, including while waiting for a fixture producer. Key-aware
  generation covers a finite domain and per-table row bound.
  Targeted probes use only 0, 1, and NULL, with at most two rows per table.
  Version 1 replay targets the exact recorded SQLite version.
- Fixture minimization reports local irreducibility for row deletions
  with foreign-key closure. Surviving cell values remain fixed.
- Result comparison accepts signed 64-bit integers and NULL only. Callers
  provide the arities and bound both streams. Column names are outside the
  comparator contract.
- The standalone search discovers counterexamples only within its fixture
  stream and budget. Corpus v2 includes a case involving 7 that the
  default standalone benchmark misses. A CLI integer domain that includes
  7 can expose it.
- SQLite is the execution and replay engine. DuckDB is a test oracle for
  selected semantics. PostgreSQL and cross-dialect execution are planned.
- The corpus benchmark records known outcomes, misses, and resource
  usage on 17 synthetic cases. Hosted CI and signed release verification
  are still pending.
