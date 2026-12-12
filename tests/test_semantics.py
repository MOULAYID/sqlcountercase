import sqlite3
from contextlib import closing
from itertools import product
from math import comb

import duckdb
import pytest

from queryproof import observation_fixtures, same_bag


@pytest.mark.parametrize("bound", range(5))
def test_fixtures_match_independent_cartesian_search(bound):
    domain = (None, -1, 0, 1)
    expected = {
        tuple(sorted(row, key=domain.index))
        for size in range(bound + 1)
        for row in product(domain, repeat=size)
    }
    fixtures = list(observation_fixtures(bound))
    assert set(fixtures) == expected
    assert len(fixtures) == comb(bound + 4, 4)
    assert fixtures == sorted(fixtures, key=lambda row: (len(row), tuple(map(domain.index, row))))


@pytest.mark.parametrize("invalid", [-1, 5, True, 2.0])
def test_invalid_fixture_bound(invalid):
    with pytest.raises(ValueError):
        observation_fixtures(invalid)


def test_bag_equality():
    rows = [(None, 1), (2, None), (None, 1)]
    assert same_bag(iter(rows), reversed(rows), left_arity=2, right_arity=2)
    assert not same_bag(rows, rows[:-1], left_arity=2, right_arity=2)
    assert not same_bag([(0, 1)], [(1, 0)], left_arity=2, right_arity=2)
    assert not same_bag([], [], left_arity=1, right_arity=2)
    assert same_bag([], [], left_arity=1, right_arity=1)
    boundary_row = (-(2**63), 2**63 - 1)
    assert same_bag([boundary_row], [boundary_row], left_arity=2, right_arity=2)


@pytest.mark.parametrize("row", [(True,), (1.0,), ("1",), (2**63,), (), [1]])
def test_unsupported_rows_are_rejected(row):
    with pytest.raises(ValueError):
        same_bag([], [row], left_arity=2, right_arity=1)


@pytest.mark.parametrize("arity", [0, -1, True, 1.0])
def test_invalid_arity(arity):
    with pytest.raises(ValueError):
        same_bag([], [], left_arity=arity, right_arity=1)


@pytest.mark.parametrize("connect", [sqlite3.connect, duckdb.connect], ids=["sqlite", "duckdb"])
def test_engine_semantics(connect):
    with closing(connect(":memory:")) as connection:
        connection.execute("CREATE TABLE observations(value INTEGER)")
        empty_count = connection.execute("SELECT COUNT(*) FROM observations").fetchall()
        assert empty_count == [(0,)]
        connection.executemany("INSERT INTO observations VALUES (?)", [(None,), (None,), (1,)])
        counts = connection.execute("SELECT COUNT(*), COUNT(value) FROM observations").fetchall()
        assert counts == [(3, 1)]
        rows = connection.execute("SELECT value FROM observations").fetchall()
        distinct = connection.execute("SELECT DISTINCT value FROM observations").fetchall()
        assert same_bag(rows, [(None,), (None,), (1,)], left_arity=1, right_arity=1)
        assert same_bag(distinct, [(None,), (1,)], left_arity=1, right_arity=1)
        assert not same_bag(rows, distinct, left_arity=1, right_arity=1)
        filtered = connection.execute("SELECT value FROM observations WHERE NOT (value = 1)")
        assert filtered.fetchall() == []
