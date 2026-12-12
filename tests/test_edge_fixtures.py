from collections import Counter

import pytest

from queryproof import (
    Column,
    ComparisonVerdict,
    ForeignKey,
    Schema,
    SearchBudget,
    Table,
    compare_selects,
    generate_edge_fixtures,
    search_fixtures,
    validate_fixture,
)


@pytest.fixture
def parent_child():
    parent = Table("Parent", (Column("Id", nullable=False),), primary_key="ID")
    child = Table(
        "Child", (Column("Id", nullable=False), Column("Parent_Id", nullable=True)),
        primary_key="Id", foreign_keys=(ForeignKey("parent_id", "PARENT"),),
    )
    return Schema((child, parent))


def test_targeted_fixtures_are_distinct_valid_and_repeatable(parent_child):
    fixtures = list(generate_edge_fixtures(parent_child))
    assert fixtures == list(generate_edge_fixtures(parent_child))
    assert fixtures[0] == {"Child": (), "Parent": ()}
    assert fixtures[1] == {"Child": ((0, 0),), "Parent": ((0,),)}
    assert len(fixtures) == len({tuple(fixture.values()) for fixture in fixtures})
    for fixture in fixtures:
        assert list(fixture) == ["Child", "Parent"]
        assert all(len(rows) <= 2 for rows in fixture.values())
        validate_fixture(parent_child, fixture)
    fixtures[0]["Child"] = ((99, None),)
    assert fixtures[1]["Child"] == ((0, 0),)


@pytest.mark.parametrize(
    ("left", "right", "index", "left_rows", "right_rows"),
    [
        ("SELECT COUNT(*) FROM t", "SELECT COUNT(value) FROM t", 3, ((1,),), ((0,),)),
        ("SELECT value FROM t", "SELECT DISTINCT value FROM t", 4, ((0,), (0,)), ((0,),)),
    ],
    ids=["nullable-count", "physical-duplicate"],
)
def test_targeted_search_finds_small_witnesses(left, right, index, left_rows, right_rows):
    schema = Schema((Table("t", (Column("value", nullable=True),)),))
    result = search_fixtures(
        schema, generate_edge_fixtures(schema), left, right, budget=SearchBudget(max_fixtures=index)
    )
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.fixtures_checked == index
    assert result.evidence is not None
    assert result.evidence.left.rows == left_rows
    assert result.evidence.right.rows == right_rows


def test_duplicate_null_rows_are_a_distinct_probe():
    schema = Schema((Table("t", (Column("value", nullable=True),)),))
    candidates = list(generate_edge_fixtures(schema))
    assert {"t": ((None,), (None,))} in candidates
    result = compare_selects(
        schema, {"t": ((None,), (None,))}, "SELECT value FROM t", "SELECT DISTINCT value FROM t"
    )
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.evidence is not None
    assert result.evidence.right.rows == ((None,),)


def test_projections_can_duplicate_payload_on_keyed_rows():
    table = Table(
        "t", (Column("payload", nullable=False), Column("id", nullable=False)), primary_key="id"
    )
    schema = Schema((table,))
    fixture = {"t": ((0, 0), (0, 1))}
    assert fixture in list(generate_edge_fixtures(schema))
    result = compare_selects(schema, fixture, "SELECT payload FROM t", "SELECT DISTINCT payload FROM t")
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND


def test_join_probe_combines_fanout_and_null_extension(parent_child):
    fixture = {"Parent": ((0,), (1,)), "Child": ((0, 0), (1, 0))}
    assert fixture in list(generate_edge_fixtures(parent_child))
    result = compare_selects(
        parent_child,
        fixture,
        "SELECT p.id, c.id FROM Parent AS p LEFT JOIN Child AS c ON p.id = c.parent_id",
        "SELECT p.id, c.id FROM Parent AS p INNER JOIN Child AS c ON p.id = c.parent_id",
    )
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.evidence is not None
    assert Counter(result.evidence.left.rows) == Counter([(0, 0), (0, 1), (1, None)])
    assert Counter(result.evidence.right.rows) == Counter([(0, 0), (0, 1)])


def test_nullable_foreign_key_probe_with_empty_parent(parent_child):
    assert {"Child": ((0, None),), "Parent": ()} in list(generate_edge_fixtures(parent_child))


def test_join_probes_include_equal_and_disjoint_values_without_schema_keys():
    left = Table("a", (Column("value", nullable=False),))
    right = Table("b", (Column("value", nullable=False),))
    schema = Schema((left, right))
    candidates = list(generate_edge_fixtures(schema))
    matching = {"a": ((0,),), "b": ((0,),)}
    disjoint = {"a": ((1,),), "b": ((0,),)}
    assert matching in candidates and disjoint in candidates
    query = "SELECT COUNT(*) FROM a JOIN b ON a.value = b.value"
    result = compare_selects(schema, disjoint, query, "SELECT COUNT(*) FROM a")
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.evidence is not None
    assert result.evidence.left.rows == ((0,),)


def test_shared_keys_close_dependencies_without_invalid_fanout():
    root = Table("root", (Column("id", nullable=False),), primary_key="id")
    middle = Table(
        "middle", (Column("id", nullable=False),), primary_key="id",
        foreign_keys=(ForeignKey("id", "root"),),
    )
    leaf = Table(
        "leaf", (Column("id", nullable=False), Column("root_ref", nullable=True)), primary_key="id",
        foreign_keys=(ForeignKey("id", "middle"), ForeignKey("root_ref", "root")),
    )
    schema = Schema((leaf, middle, root))
    fixtures = list(generate_edge_fixtures(schema))
    for fixture in fixtures:
        validate_fixture(schema, fixture)
    assert {"leaf": ((0, None), (1, None)), "middle": ((0,), (1,)), "root": ((0,), (1,))} in fixtures
    assert {"leaf": (), "middle": ((0,),), "root": ((0,), (1,))} in fixtures


def test_invalid_schema_rejected_before_iteration():
    with pytest.raises(ValueError, match="requires a Schema"):
        generate_edge_fixtures(None)
