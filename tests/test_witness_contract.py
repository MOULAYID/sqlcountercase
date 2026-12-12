"""Wire-format examples and replay observations for fixed synthetic SQL."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from queryproof import same_bag

ROOT = Path(__file__).resolve().parents[1]
COUNT_ALL = "SELECT COUNT(*) FROM observations"
COUNT_PRESENT = "SELECT COUNT(value) FROM observations"


@pytest.fixture(scope="module")
def validator():
    schema = json.loads((ROOT / "docs/witness-v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.fixture
def witness():
    return json.loads((ROOT / "examples/count_null.witness.json").read_text(encoding="utf-8"))


def decode_rows(rows):
    return [tuple(None if cell is None else int(cell) for cell in row) for row in rows]


def capture(connection, sql):
    cursor = connection.execute(sql)
    return {"arity": len(cursor.description), "rows": cursor.fetchall()}


def matches(observed, expected):
    return same_bag(
        observed["rows"],
        decode_rows(expected["rows"]),
        left_arity=observed["arity"],
        right_arity=expected["arity"],
    )


def observe_counts(witness):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations (value INTEGER)")
        connection.executemany(
            "INSERT INTO observations VALUES (?)", decode_rows(witness["fixture"]["observations"])
        )
        return capture(connection, COUNT_ALL), capture(connection, COUNT_PRESENT)


def test_example_shape_and_observations(validator, witness):
    validator.validate(witness)
    left = witness["queries"]["left"]
    right = witness["queries"]["right"]
    assert (left["sql"], right["sql"]) == (COUNT_ALL, COUNT_PRESENT)
    first, second = observe_counts(witness)
    assert first["rows"] != second["rows"]
    assert matches(first, left["expected"])
    assert matches(second, right["expected"])


@pytest.mark.parametrize("cell", [0, True, 1.5, "-0", "+1", "01", "1\n", "1e2", "1" * 20])
def test_schema_refuses_noncanonical_cells(validator, witness, cell):
    witness["fixture"]["observations"] = [[cell]]
    assert not validator.is_valid(witness)


@pytest.mark.parametrize("version", [1, "2", None])
def test_v1_schema_only_accepts_v1(validator, witness, version):
    witness["version"] = version
    assert not validator.is_valid(witness)


def test_schema_refuses_extra_member_and_requires_empty_result_arity(validator, witness):
    witness["setup_sql"] = "CREATE TABLE unexpected (id INTEGER)"
    assert not validator.is_valid(witness)
    del witness["setup_sql"]
    witness["queries"]["left"]["expected"] = {"rows": []}
    assert not validator.is_valid(witness)


def test_full_integer_range_can_round_trip(validator, witness):
    cells = ["-9223372036854775808", "9223372036854775807"]
    witness["fixture"]["observations"] = [[cell] for cell in cells]
    validator.validate(witness)
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations (value INTEGER)")
        connection.executemany(
            "INSERT INTO observations VALUES (?)", decode_rows(witness["fixture"]["observations"])
        )
        observed = capture(connection, "SELECT value FROM observations")
        assert matches(observed, {"arity": 1, "rows": [[cell] for cell in reversed(cells)]})


def test_out_of_range_value_requires_semantic_validation(validator, witness):
    expected = {"arity": 1, "rows": [["9223372036854775808"]]}
    witness["queries"]["left"]["expected"] = expected
    validator.validate(witness)
    with pytest.raises(ValueError, match="signed 64-bit"):
        matches({"arity": 1, "rows": [(1,)]}, expected)


@pytest.mark.parametrize(
    ("fixture", "still_diverges"),
    [([[None], ["5"]], True), ([["5"]], False)],
    ids=["different-divergence", "convergence"],
)
def test_changed_observation_cannot_confirm(witness, fixture, still_diverges):
    witness["fixture"]["observations"] = fixture
    left, right = observe_counts(witness)
    assert (left["rows"] != right["rows"]) == still_diverges
    assert not all(
        matches(observed, witness["queries"][side]["expected"])
        for side, observed in (("left", left), ("right", right))
    )


def test_bag_replay_ignores_row_order_but_checks_multiplicity(witness):
    witness["fixture"]["observations"] = [[None], ["1"], [None]]
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations (value INTEGER)")
        connection.executemany(
            "INSERT INTO observations VALUES (?)", decode_rows(witness["fixture"]["observations"])
        )
        plain = capture(connection, "SELECT value FROM observations")
        distinct = capture(connection, "SELECT DISTINCT value FROM observations")
    assert matches(plain, {"arity": 1, "rows": [["1"], [None], [None]]})
    assert matches(distinct, {"arity": 1, "rows": [[None], ["1"]]})
    assert not matches(plain, {"arity": 1, "rows": [[None], ["1"]]})


def test_empty_result_observation_checks_arity(validator, witness):
    witness["fixture"]["observations"] = []
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations (value INTEGER)")
        left = capture(connection, "SELECT value FROM observations")
        right = capture(connection, "SELECT value, NULL FROM observations")
    witness["queries"] = {
        "left": {"sql": "SELECT value FROM observations", "expected": left},
        "right": {"sql": "SELECT value, NULL FROM observations", "expected": right},
    }
    validator.validate(witness)
    assert left["rows"] == right["rows"] == []
    assert matches(left, left)
    assert matches(right, right)
    assert not matches(left, right)


@pytest.mark.parametrize("parent_reference", [None, "9"], ids=["nullable-key", "orphan-key"])
def test_keyed_fixture_shape_and_foreign_key_enforcement(validator, witness, parent_reference):
    witness["schema"]["tables"] = [
        {
            "name": "parent",
            "columns": [{"name": "id", "type": "INTEGER", "nullable": False}],
            "primary_key": "id",
            "foreign_keys": [],
        },
        {
            "name": "child",
            "columns": [
                {"name": "id", "type": "INTEGER", "nullable": False},
                {"name": "parent_id", "type": "INTEGER", "nullable": True},
            ],
            "primary_key": "id",
            "foreign_keys": [{"column": "parent_id", "references_table": "parent"}],
        },
    ]
    witness["fixture"] = {"parent": [["1"]], "child": [["2", parent_reference]]}
    witness["queries"] = {
        "left": {"sql": "SELECT COUNT(*) FROM child", "expected": {"arity": 1, "rows": [["1"]]}},
        "right": {
            "sql": "SELECT COUNT(parent_id) FROM child",
            "expected": {"arity": 1, "rows": [["0"]]},
        },
    }
    validator.validate(witness)
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        connection.executescript(
            """
            CREATE TABLE parent (id INTEGER NOT NULL PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE child (
                id INTEGER NOT NULL PRIMARY KEY,
                parent_id INTEGER REFERENCES parent(id)
            ) WITHOUT ROWID;
            """
        )
        parent_rows = decode_rows(witness["fixture"]["parent"])
        connection.executemany("INSERT INTO parent VALUES (?)", parent_rows)
        child_rows = decode_rows(witness["fixture"]["child"])
        if parent_reference is not None:
            with pytest.raises(sqlite3.IntegrityError):
                connection.executemany("INSERT INTO child VALUES (?, ?)", child_rows)
        else:
            connection.executemany("INSERT INTO child VALUES (?, ?)", child_rows)
            assert matches(
                capture(connection, "SELECT COUNT(*) FROM child"),
                witness["queries"]["left"]["expected"],
            )
            assert matches(
                capture(connection, "SELECT COUNT(parent_id) FROM child"),
                witness["queries"]["right"]["expected"],
            )
