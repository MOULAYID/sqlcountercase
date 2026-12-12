from itertools import combinations_with_replacement, islice

import pytest

from queryproof import (
    Column,
    ComparisonVerdict,
    ForeignKey,
    Schema,
    SearchBudget,
    Table,
    generate_fixtures,
    search_fixtures,
    validate_fixture,
)


@pytest.fixture
def parent_child():
    parent = Table("Parent", (Column("Id", nullable=False),), primary_key="ID")
    child = Table(
        "Child", (Column("Parent_Id", nullable=True),),
        foreign_keys=(ForeignKey("parent_id", "PARENT"),),
    )
    return Schema((child, parent))


def test_small_domain_matches_independent_fixture_enumeration(parent_child):
    domain = (0, 1)
    expected = set()
    for parent_ids in [(), (0,), (1,), (0, 1)]:
        for size in range(3):
            for child_ids in combinations_with_replacement(range(3), size):
                values = tuple((None, *domain)[index] for index in child_ids)
                if all(value is None or value in parent_ids for value in values):
                    expected.add((tuple((value,) for value in values),
                                  tuple((value,) for value in parent_ids)))
    actual = list(generate_fixtures(parent_child, integer_domain=domain))
    bags = [(fixture["Child"], fixture["Parent"]) for fixture in actual]
    assert len(bags) == len(set(bags))
    assert set(bags) == expected
    for fixture in actual:
        validate_fixture(parent_child, fixture)


def test_generation_is_repeatable_and_keeps_declared_spelling_and_order(parent_child):
    first = list(generate_fixtures(parent_child, max_rows_per_table=1, integer_domain=(2, -1)))
    second = list(generate_fixtures(parent_child, max_rows_per_table=1, integer_domain=(2, -1)))
    assert first == second
    assert first[:4] == [
        {"Child": (), "Parent": ()},
        {"Child": ((None,),), "Parent": ()},
        {"Child": (), "Parent": ((2,),)},
        {"Child": ((None,),), "Parent": ((2,),)},
    ]
    assert list(first[0]) == ["Child", "Parent"]
    first[0]["Child"] = ((999,),)
    assert second[0]["Child"] == ()
    assert first[1]["Child"] == ((None,),)


def test_zero_rows_yields_only_the_all_empty_fixture(parent_child):
    assert list(generate_fixtures(parent_child, max_rows_per_table=0)) == [
        {"Child": (), "Parent": ()}
    ]


def test_required_and_shared_primary_foreign_keys_follow_parent_cardinality():
    parent = Table("parent", (Column("id", nullable=False),), primary_key="id")
    shared = Table(
        "shared", (Column("note", nullable=True), Column("id", nullable=False)), primary_key="id",
        foreign_keys=(ForeignKey("id", "parent"),),
    )
    dependent = Table(
        "dependent", (Column("ref", nullable=False),),
        foreign_keys=(ForeignKey("ref", "shared"),),
    )
    schema = Schema((dependent, shared, parent))
    fixtures = list(generate_fixtures(schema, integer_domain=(7,)))
    for fixture in fixtures:
        validate_fixture(schema, fixture)
        assert len(fixture["shared"]) <= len(fixture["parent"])
        if not fixture["shared"]:
            assert fixture["dependent"] == ()
    assert {
        row[0] for fixture in fixtures for row in fixture["shared"]
    } == {None, 7}
    assert any(fixture["dependent"] == ((7,), (7,)) for fixture in fixtures)


def test_multiple_foreign_keys_draw_from_their_own_parent():
    a = Table("a", (Column("id", nullable=False),), primary_key="id")
    b = Table("b", (Column("id", nullable=False),), primary_key="id")
    child = Table(
        "child", (Column("a_id", nullable=False), Column("b_id", nullable=True)),
        foreign_keys=(ForeignKey("a_id", "a"), ForeignKey("b_id", "b")),
    )
    schema = Schema((child, b, a))
    fixtures = list(generate_fixtures(schema, max_rows_per_table=1, integer_domain=(1, 2)))
    for fixture in fixtures:
        validate_fixture(schema, fixture)
    assert {"a": ((1,),), "b": ((2,),), "child": ((1, 2),)} in fixtures
    assert {"a": ((1,),), "b": (), "child": ((1, None),)} in fixtures


def test_key_in_middle_preserves_column_positions_and_payload_combinations():
    table = Table(
        "keyed",
        (Column("left", nullable=False), Column("id", nullable=False), Column("right", nullable=True)),
        primary_key="id",
    )
    schema = Schema((table,))
    fixtures = list(generate_fixtures(schema, integer_domain=(-(2**63), 2**63 - 1)))
    for fixture in fixtures:
        validate_fixture(schema, fixture)
    lower, upper = -(2**63), 2**63 - 1
    assert {"keyed": ((upper, lower, None), (lower, upper, upper))} in fixtures
    assert len(fixtures) == 1 + 2 * 6 + 6**2


def test_wide_keyless_table_streams_without_materializing_cartesian_rows():
    table = Table("wide", tuple(Column(f"c{index}", nullable=False) for index in range(80)))
    schema = Schema((table,))
    first = list(islice(generate_fixtures(schema, integer_domain=(0, 1)), 3))
    assert first == [{"wide": ()}, {"wide": ((0,) * 80,)}, {"wide": (((0,) * 79 + (1,)),)}]


def test_search_consumes_generated_fixtures_with_foreign_keys(parent_child):
    result = search_fixtures(
        parent_child,
        generate_fixtures(parent_child, max_rows_per_table=1, integer_domain=(1,)),
        "SELECT COUNT(*) FROM Parent AS p LEFT JOIN Child AS c ON p.Id = c.Parent_Id",
        "SELECT COUNT(*) FROM Parent AS p INNER JOIN Child AS c ON p.Id = c.Parent_Id",
        budget=SearchBudget(max_fixtures=3),
    )
    assert result.verdict is ComparisonVerdict.COUNTEREXAMPLE_FOUND
    assert result.fixtures_checked == 3
    assert result.evidence is not None
    assert result.evidence.fixture == {"Child": (), "Parent": ((1,),)}


@pytest.mark.parametrize(
    "domain", [(), (1, 1), (True,), (0.0,), (None,), (2**63,), (-(2**63) - 1,), [1]]
)
def test_invalid_integer_domain_rejected_before_iteration(parent_child, domain):
    with pytest.raises(ValueError, match="integer_domain"):
        generate_fixtures(parent_child, integer_domain=domain)


@pytest.mark.parametrize("bound", [-1, True, 1.0])
def test_invalid_row_bound_rejected_before_iteration(parent_child, bound):
    with pytest.raises(ValueError, match="max_rows_per_table"):
        generate_fixtures(parent_child, max_rows_per_table=bound)
