"""Tests for bottom-up A* with h_zero. A* must match DP's C_out on every query."""

import pytest

from src.search.astar import astar
from src.core.cost import c_out, load_cards, tables
from src.search.dp import JOB_DIR, dp, job_queries
from src.core.query_graph import parse_file


def run(q):
    g = parse_file(JOB_DIR / f"{q}.sql")
    pg = load_cards(q)
    return g, pg, astar(g, pg)


def test_1a():
    g, pg, r = run("1a")
    assert r.finished
    assert r.c_out == 12874
    assert r.cost == 12874 - 110             # Def. 4 excludes the final result
    assert tables(r.plan) == set(g.relations)
    assert r.c_out == c_out(r.plan, pg)      # no cross products (no KeyError)


def test_1a_skips_expensive_states():
    """A* stops after a handful of expansions; it never needs the 1.38M state."""
    _, _, r = run("1a")
    assert r.expanded < 10


@pytest.mark.parametrize("q", job_queries())
def test_matches_dp(q):
    g, pg, r = run(q)
    assert r.finished
    assert tables(r.plan) == set(g.relations)
    assert r.c_out == dp(g, pg).c_out


def test_expansion_limit():
    g = parse_file(JOB_DIR / "29a.sql")
    r = astar(g, load_cards("29a"), max_expansions=10)
    assert not r.finished and r.plan is None
