# Formal specification

## First executable slice

The fixture schema is one table `observations(value INTEGER NULL)`, with no
keys and no row identity in the comparison. A fixture is a bag of zero to
`max_rows` rows, over the domain `(NULL, -1, 0, 1)`. The generator emits one
canonical insertion sequence per bag, by increasing cardinality and then by
domain index. A bag with sorted indices is unique, so combinations with
replacement enumerate each bag exactly once. With four values the number
through bound b is C(b+4, 4), including the empty bag. The supported bounds
are 0 through 4.

The comparator accepts a result arity and a stream of tuples for each result.
Tuples have positional columns, each exactly a Python signed 64-bit integer
or None. Arity, including the arity of an empty result, and tuple multiplicities
must agree. Two NULL cells at the same position of a result row match for
comparison. This is separate from SQL predicate evaluation, where ordinary
comparisons to NULL produce UNKNOWN and WHERE retains only TRUE rows.
Counting each row associates a unique nonnegative multiplicity with every
distinct tuple, so equal counts and arity are necessary and sufficient for
this definition of result equality. The comparator raises on malformed
results and cells outside the domain. Its space consumption grows with the
number of distinct row tuples. Callers must bound result streams.

The executable SQL example runs two fixed queries on each fixture in a
fresh in-memory SQLite database. COUNT(*) counts all rows. COUNT(value)
counts rows with a non-NULL value. The empty fixture yields zero for both.
A single NULL yields one and zero respectively. Tests compare explicit
expected rows from SQLite and DuckDB. Fixture generation is independently
tested against a Cartesian enumeration and canonicalization.

## MVP SELECT and schema contract

This contract specifies the future SQLite runner. SQLCountercase implements
logical schema declarations, finite fixture generation, bag comparison,
and SELECT admission and name binding.
The tests exercise the proposed SQL semantics with fixed queries and fixtures.

### Schema and valid instances

The Python schema model validates declaration structure and resolves key
references using ASCII case-insensitive names. It preserves declared
names and the order of tables and columns. `validate_fixture` checks the
rules below on in-memory mappings of lists or tuples of row tuples.
It collects primary keys from validated rows before checking foreign key
membership, independent of declaration and fixture order.

`generate_fixtures` enumerates valid instances for any supported schema
within a finite integer domain and per-table row bound. The
[generation contract](docs/fixture-generation.md) defines its traversal
and coverage.

`generate_edge_fixtures` supplies a deterministic subset of small,
schema-valid fixtures for NULL, duplicate-row, and join scenarios.
Search exhaustion over this stream covers the emitted probes.

- The structured schema declares at least one regular table, each with a
  nonempty ordered column list. Logical names match ASCII
  `[A-Za-z_][A-Za-z0-9_]*`. Table names and column names within each table
  must be unique after ASCII lowercasing. Reserve table names beginning
  with `sqlite_` and reserve the column spellings `rowid`, `_rowid_` and `oid`.
  The adapter quotes declared identifiers when rendering its own SQL.
- Every column has type INTEGER and explicit nullability. A fixture maps
  each declared table to exactly one finite row bag, possibly empty.
  Map keys use the declared table spellings. Tuples match column count and
  order. Each non-NULL cell is an exact signed
  64-bit integer. The Python boundary rejects bool, float, text and values
  outside the range, even if SQLite would coerce an input. Python None
  represents SQL NULL and is valid only for a nullable column.
- A table has zero or one single-column primary key referencing a declared
  nonnullable column of that table. Every row must supply a non-NULL key.
  For each key value there is at most one row, including exact duplicates.
  Tables without primary keys can store multiple copies of a row.
- A single-column foreign key maps one declared child column to the
  declared primary key of another table. A child column can declare at most
  one foreign key. Every non-NULL child key must equal a present parent key
  in the same fixture. A NULL child key satisfies the reference condition
  when the column admits NULL. Several child rows may reference the same
  parent. Parent and child keys need no ordering relationship.
- The table dependency graph must be acyclic. Self-references, cycles,
  composite keys, references to non-primary keys, user-supplied DDL,
  defaults, generated columns, unique/check constraints, and foreign-key
  actions or deferral are outside this MVP. An acyclic dependency graph
  admits a parent-first topological load, so immediate foreign-key checks
  accept every otherwise valid instance.

The [SQLite execution adapter](docs/sqlite-execution.md) validates logical
values before passing them to SQLite, binds every cell as a parameter,
and enables and verifies `PRAGMA foreign_keys` outside a transaction on
each fresh connection before creating or loading the fixture. It renders
keyed tables with explicit `NOT NULL` and `WITHOUT ROWID`.
A rowid table's `INTEGER PRIMARY KEY` can turn an explicitly
supplied NULL into an automatically assigned key. That behavior would
change the fixture. The binder exposes only declared columns even on
keyless, ordinary rowid tables. [SQLite CREATE TABLE](https://sqlite.org/lang_createtable.html) ·
[SQLite foreign keys](https://sqlite.org/foreignkeys.html)

### Query grammar and binding

- Admit one `SELECT [DISTINCT] projection FROM source [joins] [WHERE predicate]`
  with an optional final semicolon and ASCII SQL whitespace. Keywords and
  unquoted identifiers use SQLite's ASCII case-insensitive spelling.
  Query names exclude SQLite keywords and the boolean spellings TRUE and
  FALSE. Comments and quoted query names are outside the fragment.
  A source names a declared
  table, optionally with `AS alias`. An alias replaces the table name as
  its query-visible qualifier. Visible source names must be distinct.
  A qualified column must resolve to one declared column in that source.
  An unqualified column must resolve to exactly one declared column among
  visible sources. Reject unknown names, ambiguous references, schema
  qualifiers and all references to implicit columns.
- `JOIN`, `INNER JOIN`, `LEFT JOIN`, and `LEFT OUTER JOIN` extend the FROM
  clause left to right. Each requires `ON` with an equality between a
  column in the newly introduced source and a column from a preceding
  source. Reject forward references. An unqualified ON column must also
  be unambiguous across the entire FROM clause, including later sources,
  to match native SQLite binding. Self-joins are legal with distinct
  visible names.
- Scalar terms are column references, base-10 signed 64-bit integer
  literals (including the minimum signed integer), NULL, and parentheses
  around these terms. WHERE predicates use scalar comparisons `=`, `<>`,
  `<`, `<=`, `>`, `>=`, scalar `IS NULL` and `IS NOT NULL`, and
  `NOT`, `AND`, `OR` with standard SQLite precedence and parentheses.
  Bare scalars in predicate position and arithmetic are excluded.
- The nonempty projection is either a list of scalar terms or a list of
  ungrouped `COUNT(*)` and `COUNT(column)` calls. Mixed aggregate and scalar
  projections are invalid in this contract. `DISTINCT` is allowed on scalar
  projections. Aggregate DISTINCT, projection aliases and wildcard
  projections are outside the fragment.
- Reject other grammar or unresolved input before execution. Examples
  include quoted query identifiers, `USING`, NATURAL/CROSS/RIGHT/FULL joins,
  GROUP BY, HAVING, ORDER BY, LIMIT, set operators, parameters, subqueries,
  CTEs, windows, schema access, nondeterministic functions, other functions,
  casts, string/real literals and non-SELECT statements. Grammar admission
  is separate from the adapter's safety controls.

The Python admission function caps SQL text at 65,536 characters and
recursive expression nesting at 64 parser levels. It returns static bindings
without running SQLite. The execution adapter verifies engine result
metadata and enforces execution limits. [SQLite keywords](https://sqlite.org/lang_keywords.html) ·
[SQLite expressions](https://sqlite.org/lang_expr.html)

### Evaluation and observation

WHERE and ON retain a candidate exactly when the predicate is TRUE.
Ordinary comparisons against NULL yield UNKNOWN, `IS NULL` and
`IS NOT NULL` return TRUE or FALSE, and NOT preserves UNKNOWN. AND yields
FALSE when either operand is FALSE and TRUE when both are TRUE. OR yields
TRUE when either operand is TRUE and FALSE when both are FALSE. The
remaining AND/OR inputs yield UNKNOWN.

INNER JOIN emits one row per TRUE pairing, preserving multiplicities. LEFT
JOIN also emits one NULL-extended row per unmatched left row. Outer join
NULL extension can produce a NULL in a result even when the column was
declared nonnullable in the schema. WHERE evaluates after the joins.
DISTINCT collapses identical projected tuples, including tuples with NULLs
in corresponding positions. Ungrouped COUNT produces one output row even
on empty input, with zero in each COUNT position. COUNT(*) counts all
post-filter rows. COUNT(column) counts rows whose column value is non-NULL.
[SQLite SELECT](https://sqlite.org/lang_select.html)

Evaluate both queries against the same valid instance and named engine
version. The observation is the result arity and bag of positional tuples.
Column labels and engine row order are outside the observation. A valid
comparison can distinguish arity even when both bags are empty.

A counterexample is a valid instance on which both queries execute
successfully and their comparable results differ. Record the queries,
schema, fixture rows, engine and version, and both results for replay.
The [version 1 witness contract](docs/witness-format.md) defines their
portable representation and the separate replay outcomes.
One witness refutes equivalence under that dialect and schema. A finite
sample cannot justify an unbounded claim. The [single-fixture runner](docs/comparison-runner.md)
returns the following verdicts:

- `COUNTEREXAMPLE_FOUND` for a completed comparison with differing observations.
- `NO_COUNTEREXAMPLE_FOUND` for matching observations on the supplied fixture.
- `INCONCLUSIVE` when a resource budget prevents a complete observation.
- `UNSUPPORTED` for requests outside the supported semantics.
- `INVALID_FIXTURE` for a fixture that fails validation.
- `EXECUTION_ERROR` for a failed execution of an admitted query or fixture.

[Bounded search](docs/bounded-search.md) extends these verdicts to a
caller-supplied fixture stream. It reports `NO_COUNTEREXAMPLE_FOUND` only
after exhaustion and `INCONCLUSIVE` when a budget prevents completion.

[Fixture minimization](docs/fixture-minimization.md) re-executes both
queries after deleting rows and their foreign-key dependents. Its
completion guarantee concerns single-row deletions with dependent closure.

Reserve `EQUIVALENT_WITHIN_SUPPORTED_FORMAL_SCOPE` for a future sound
procedure with explicit assumptions, including domain and cardinality
bounds if used.
