"""Tests for step 9 (plan quality). See baseline/build_notes/step9_results.md."""

import math

import pytest

from src.core.cost import c_out, load_cards
from src.search.dp import JOB_DIR, dp
from src.core.query_graph import parse_file
from src.results import check, geo_mean, percentile, score_all
from src.search.run_search import RESULTS_DIR, plan_from_json, plan_to_json, run


@pytest.mark.parametrize("plan", ["a", ((("a", "b"), "c"), "d"), (("a", "b"), ("c", ("d", "e")))])
def test_plan_json_round_trip(plan):
    assert plan_from_json(plan_to_json(plan)) == plan


def test_6a_quality():
    """DP with estimates picks a plan 2.45x worse than the oracle."""
    g = parse_file(JOB_DIR / "6a.sql")
    true = load_cards("6a", "true")
    est_plan = dp(g, load_cards("6a", "pg_est")).plan
    oracle = dp(g, true).plan
    assert c_out(oracle, true) == 512
    assert c_out(est_plan, true) == 1255
    assert round(c_out(est_plan, true) / c_out(oracle, true), 2) == 2.45


def test_missing_true_counts_are_skipped():
    out = run("dp", "true", ["6a", "29a"])
    assert "6a" in out and "29a" not in out
    assert out["_meta"]["skipped"] == ["29a"]


def test_geo_mean_and_percentile():
    assert math.isclose(geo_mean([1, 100]), 10)
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2], 0.9) == pytest.approx(1.9)


needs_results = pytest.mark.skipif(not (RESULTS_DIR / "dp_true.json").exists(),
                                   reason="run `python -m src.search.run_search` first")


@needs_results
def test_all_checks_pass():
    rows, skipped, zero = score_all()
    assert len(rows) + len(zero) == 111
    assert set(skipped) == {"29a", "29c"}
    assert {r.query for r in zero} == {"5a", "5b"}
    assert check(rows) == []
