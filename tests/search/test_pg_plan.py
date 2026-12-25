"""Tests for reading PostgreSQL's plan. See baseline/build_notes/step7_pg_plan.md."""

import pytest

from src.core.cost import c_out, load_cards
from src.search.dp import dp
from src.search.pg_plan import (JOB_DIR, PLANS_DIR, check_plan, is_left_deep, job_queries,
                         leaves, load_plan_json, score, to_plan)
from src.core.query_graph import parse_file


def scan(alias, node_type="Seq Scan", **extra):
    return {"Node Type": node_type, "Alias": alias, **extra}


def wrap(node_type, child):
    return {"Node Type": node_type, "Plans": [child]}


def join(node_type, left, right):
    return {"Node Type": node_type, "Plans": [left, right]}


# ---------------------------------------------------------- hand-made trees

def test_two_tables_with_hash_wrapper():
    node = join("Hash Join", scan("a"), wrap("Hash", scan("b")))
    assert to_plan(node) == ("a", "b")


def test_bitmap_scan_stops_at_alias():
    node = scan("a", "Bitmap Heap Scan",
                Plans=[{"Node Type": "Bitmap Index Scan"}])
    assert to_plan(node) == "a"


def test_top_aggregate_is_skipped():
    inner = join("Nested Loop", join("Hash Join", scan("a"), scan("b")), scan("c"))
    assert to_plan(wrap("Aggregate", inner)) == to_plan(inner) == (("a", "b"), "c")


def test_unknown_node_raises():
    with pytest.raises(ValueError, match="Result"):
        to_plan({"Node Type": "Result"})


def test_left_deep_and_bushy():
    assert is_left_deep(((("a", "b"), "c"), "d"))
    assert not is_left_deep((("a", "b"), ("c", "d")))


def test_check_plan_catches_repeats_and_missing():
    check_plan((("a", "b"), "c"), {"a", "b", "c"})
    with pytest.raises(ValueError):
        check_plan((("a", "b"), "a"), {"a", "b", "c"})
    with pytest.raises(ValueError):
        check_plan(("a", "b"), {"a", "b", "c"})


# ---------------------------------------------------------- real EXPLAIN files

needs_plans = pytest.mark.skipif(not (PLANS_DIR / "1a.json").exists(),
                                 reason="run `python -m src.search.pg_plan collect` first")


@needs_plans
def test_real_1a():
    plan = to_plan(load_plan_json("1a"))
    assert plan == (((("it", "mi_idx"), "mc"), "ct"), "t")
    assert c_out(plan, load_cards("1a", "pg_est")) == 12874


@needs_plans
def test_32a_uses_implied_join():
    """PostgreSQL joins mk and ml directly (implied predicate). No cross product."""
    r = score("32a", "pg_est")
    assert r.plan == ((((("k", "mk"), "ml"), "lt"), "t1"), "t2")
    assert r.cross == 0


@needs_plans
def test_33a_has_cross_products():
    """GEQO joins 1-row tables (it2, kt2) with no join predicate."""
    assert score("33a", "pg_est").cross == 2


@needs_plans
@pytest.mark.parametrize("q", job_queries())
def test_all_queries(q):
    """Every table once. C_out is at least DP's (DP is optimal for C_out)."""
    g = parse_file(JOB_DIR / f"{q}.sql")
    r = score(q, "pg_est")
    assert sorted(leaves(r.plan)) == sorted(g.relations)
    assert r.c_out >= dp(g, load_cards(q, "pg_est")).c_out
