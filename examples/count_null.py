"""Find a COUNT regression using fixed queries and synthetic SQLite fixtures."""

import json
from queryproof import Column, ComparisonVerdict, Schema, Table, generate_fixtures, search_fixtures

SCHEMA = Schema((Table("observations", (Column("value", nullable=True),)),))
REFERENCE = "SELECT COUNT(*) FROM observations"
CANDIDATE = "SELECT COUNT(value) FROM observations"


def main() -> None:
    result = search_fixtures(SCHEMA, generate_fixtures(SCHEMA), REFERENCE, CANDIDATE)
    if result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND:
        evidence = result.evidence
        assert evidence is not None
        print(json.dumps({
            "sqlite_version": evidence.left.engine_version,
            "schema": "CREATE TABLE observations(value INTEGER)",
            "fixture": [value for (value,) in evidence.fixture["observations"]],
            "reference": REFERENCE,
            "candidate": CANDIDATE,
            "reference_rows": evidence.left.rows,
            "candidate_rows": evidence.right.rows,
            "fixtures_tested": result.fixtures_checked,
        }, indent=2))
        return
    if result.diagnostic is not None:
        raise SystemExit(f"{result.verdict}: {result.diagnostic.message}")
    raise SystemExit("Expected COUNT regression was not detected")


if __name__ == "__main__":
    main()
