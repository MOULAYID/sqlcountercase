"""Typed schema declarations, fixture generation, and SQL result comparison."""

from .duckdb_adapter import (
    DuckDBExecutionError,
    DuckDBLimitExceeded,
    DuckDBLimits,
    DuckDBResult,
    execute_duckdb,
)
from .edge_fixtures import generate_edge_fixtures
from .fixtures import observation_fixtures, validate_fixture
from .generation import generate_fixtures
from .postgres_adapter import (
    PostgreSQLExecutionError,
    PostgreSQLLimitExceeded,
    PostgreSQLLimits,
    PostgreSQLResult,
    execute_postgres,
)
from .reduction import MinimizationResult, minimize_fixture
from .replay import ReplayResult, ReplayVerdict, replay_witness
from .results import same_bag
from .runner import (
    ComparisonDiagnostic,
    ComparisonEvidence,
    ComparisonResult,
    ComparisonVerdict,
    compare_selects,
)
from .schema import Column, ColumnType, ForeignKey, Schema, Table
from .search import SearchBudget, SearchResult, search_fixtures
from .select import BoundColumn, BoundSelect, BoundSource, UnsupportedSelect, admit_select
from .sqlite_adapter import (
    SQLiteExecutionError,
    SQLiteLimitExceeded,
    SQLiteLimits,
    SQLiteResult,
    execute_sqlite,
)
from .witness import (
    UnsupportedWitnessVersion,
    Witness,
    WitnessError,
    WitnessSizeExceeded,
    dumps_witness,
    loads_witness,
)

__all__ = [
    "BoundColumn",
    "BoundSelect",
    "BoundSource",
    "Column",
    "ColumnType",
    "ComparisonDiagnostic",
    "ComparisonEvidence",
    "ComparisonResult",
    "ComparisonVerdict",
    "DuckDBExecutionError",
    "DuckDBLimitExceeded",
    "DuckDBLimits",
    "DuckDBResult",
    "ForeignKey",
    "MinimizationResult",
    "PostgreSQLExecutionError",
    "PostgreSQLLimitExceeded",
    "PostgreSQLLimits",
    "PostgreSQLResult",
    "ReplayResult",
    "ReplayVerdict",
    "Schema",
    "SearchBudget",
    "SearchResult",
    "SQLiteExecutionError",
    "SQLiteLimitExceeded",
    "SQLiteLimits",
    "SQLiteResult",
    "Table",
    "UnsupportedSelect",
    "UnsupportedWitnessVersion",
    "Witness",
    "WitnessError",
    "WitnessSizeExceeded",
    "admit_select",
    "compare_selects",
    "dumps_witness",
    "execute_duckdb",
    "execute_postgres",
    "execute_sqlite",
    "generate_edge_fixtures",
    "generate_fixtures",
    "loads_witness",
    "minimize_fixture",
    "observation_fixtures",
    "replay_witness",
    "same_bag",
    "search_fixtures",
    "validate_fixture",
]
