# Key-aware fixture generation

`generate_fixtures(schema, *, max_rows_per_table=2, integer_domain=(-1, 0, 1))`
streams synthetic fixtures for the typed MVP schema. Choose a nonnegative
per-table row bound and a nonempty tuple of distinct signed 64-bit Python
integers. Every fixture is a fresh mapping of exact declared table names
to tuples of positional rows, including empty tables.

The generator traverses the dependency graph in parent-first order. For
each table it tries the empty bag, then larger bags within the bound.
Nullable columns add NULL before their integer choices. A foreign key
draws its integer choices from the current parent fixture's primary keys.
With an empty parent, a nullable reference can hold NULL and a required
reference leaves the child table empty. A primary-key column that is also
a foreign key chooses distinct values from its parent's keys.

Keyed tables enumerate combinations of distinct primary keys and all
assignments of the other cells. Within a keyed bag, the chosen key order
fixes row order. For keyless tables a nondecreasing sequence of Cartesian
row indices represents each bag once, including duplicate rows. Decoding
indices on demand avoids materializing the Cartesian row space.

This enumeration is exhaustive within its row bound and integer domain,
up to row permutation. For a fixed parent fixture, the column domains
contain exactly the allowed cell choices. The two table enumerators cover
all valid bags over those choices, with key uniqueness built into the
keyed enumerator. Parent-first traversal then extends each parent choice
with all valid dependent choices. Exact table spellings and declaration
order are preserved in the resulting mappings.

The all-empty fixture comes first. Subsequent fixtures follow a
deterministic depth-first traversal using the supplied integer order.
The traversal groups fixtures by shared parent choices. The total space
grows combinatorially. Use [bounded search](bounded-search.md) for early
termination and a count or wall-clock budget. Full coverage of the
configured domain requires completing the enumeration.

## Targeted edge fixtures

`generate_edge_fixtures(schema)` streams a finite set of schema-driven
probes using integers 0 and 1 and at most two rows per table. It accepts
the same schema as `generate_fixtures` and yields the same fixture shape.
Identical fixtures are emitted once.

| Probe | Shape |
|---|---|
| Empty and matched inputs | All tables empty, then one all-zero row per table. |
| NULL | A singleton with each nullable column set to NULL in turn. A nullable foreign key can use NULL with its parent empty. |
| Duplicates | Two identical rows in a keyless table, or two distinct primary keys with identical payloads in a keyed table. A second probe sets nullable payload columns to NULL on both rows. |
| Declared joins | Two parent rows, with children referencing the first. The second parent remains unmatched for that foreign key. When the child key permits fanout, two children reference the first parent. |
| Joins without foreign keys | All-zero matched inputs and populated probes that shift one table's independent integer values to 1. Required foreign-key rows are preserved. |

Sparse probes populate only requested tables and ancestors required by
their foreign keys. A shared primary and foreign key propagates the
requested value to the parent. Other non-NULL foreign keys reference key
0. Dependencies are resolved before rows are emitted, so the two-row
bound also applies to automatically populated ancestors.

The stream starts with the empty and all-zero fixtures, then visits
tables and their column and foreign-key declarations in order. These
probes are a heuristic for early witness discovery. For exhaustive
coverage within a finite domain, use `generate_fixtures`.
