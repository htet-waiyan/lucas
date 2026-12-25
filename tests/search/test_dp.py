"""Tests for DP join ordering. See baseline/build_notes/step5_dp.md."""

from functools import lru_cache

import pytest

from src.core.cost import c_out, load_cards, tables
from src.search.dp import JOB_DIR, dp, job_queries
from src.core.query_graph import parse_file

PLAN_A = (((("ct", "mc"), "mi_idx"), "it"), "t")     # 17,308
PLAN_C = (("ct", "mc"), (("it", "mi_idx"), "t"))     # 29,177


def all_plans(g):
    """Brute force: every bushy plan without cross products. Small queries only."""
    edges = g.edges()

    def linked(a, b):
        return any(frozenset((x, y)) in edges for x in a for y in b)

    @lru_cache(maxsize=None)
    def plans(S):
        if len(S) == 1:
            return [next(iter(S))]
        items = sorted(S)
        first, rest = items[0], items[1:]
        out = []
        for mask in range(2 ** len(rest) - 1):
            S1 = frozenset([first] + [rest[i] for i in range(len(rest)) if mask >> i & 1])
            S2 = S - S1
            if g.is_connected(S1) and g.is_connected(S2) and linked(S1, S2):
                out += [(p1, p2) for p1 in plans(S1) for p2 in plans(S2)]
        return out

    return plans(frozenset(g.relations))


@pytest.fixture(scope="module")
def r1a():
    g = parse_file(JOB_DIR / "1a.sql")
    return g, load_cards("1a"), dp(g, load_cards("1a"))


def test_1a_cost(r1a):
    g, pg, r = r1a
    assert r.c_out == 12874
    assert r.c_out == c_out(r.plan, pg)
    assert r.cost == 12874 - 110            # Def. 4 excludes the final result


def test_1a_plan_is_complete(r1a):
    g, pg, r = r1a
    assert tables(r.plan) == set(g.relations)


def test_1a_beats_hand_plans(r1a):
    g, pg, r = r1a
    assert r.c_out <= c_out(PLAN_A, pg)
    assert r.c_out <= c_out(PLAN_C, pg)


SMALL = [q for q in job_queries() if len(parse_file(JOB_DIR / f"{q}.sql").relations) <= 6]


@pytest.mark.parametrize("q", SMALL)
def test_matches_brute_force(q):
    """DP's cost equals the cheapest of all plans, on every query with up to 6 tables."""
    g = parse_file(JOB_DIR / f"{q}.sql")
    pg = load_cards(q)
    cheapest = min(c_out(p, pg) for p in all_plans(g))
    assert dp(g, pg).c_out == cheapest


def test_brute_force_covers_some_queries():
    assert len(SMALL) >= 10


@pytest.mark.parametrize("q", ["2a", "8a", "17a", "33a"])
def test_mid_size_queries(q):
    """Complete plan, no cross products (c_out would raise KeyError)."""
    g = parse_file(JOB_DIR / f"{q}.sql")
    pg = load_cards(q)
    r = dp(g, pg)
    assert tables(r.plan) == set(g.relations)
    assert r.c_out == c_out(r.plan, pg)
