"""Tests for the C_out cost model, using query 1a and PostgreSQL estimates.

Expected numbers are worked out by hand in
baseline/build_notes/step4_c_out.md.
"""

import pytest

from src.core.cost import c_out, edge_weight, key, load_cards, show, tables

ALL_1A = {"ct", "it", "mc", "mi_idx", "t"}
PLAN_A = (((("ct", "mc"), "mi_idx"), "it"), "t")
PLAN_B = (((("it", "mi_idx"), "mc"), "ct"), "t")
PLAN_C = (("ct", "mc"), (("it", "mi_idx"), "t"))


@pytest.fixture(scope="module")
def pg():
    return load_cards("1a", "pg_est")


def test_key_is_sorted():
    assert key({"mc", "ct"}) == "ct-mc"
    assert key(["t", "mi_idx", "mc"]) == "mc-mi_idx-t"


def test_tables():
    assert tables("ct") == {"ct"}
    assert tables(PLAN_C) == ALL_1A


def test_table_costs_zero(pg):
    assert c_out("ct", pg) == 0


def test_one_join(pg):
    assert c_out(("ct", "mc"), pg) == 4641
    assert c_out(("mc", "ct"), pg) == 4641        # order inside a join does not matter


@pytest.mark.parametrize("plan, expected", [
    (PLAN_A, 4641 + 12447 + 110 + 110),           # 17,308
    (PLAN_B, 12213 + 441 + 110 + 110),            # 12,874
    (PLAN_C, 4641 + 12213 + 12213 + 110),         # 29,177 (bushy)
])
def test_whole_plans(pg, plan, expected):
    assert c_out(plan, pg) == expected


def test_def4_sum_along_plan_a(pg):
    """Adding Def. 4 edge weights along plan A = C_out minus the final result."""
    steps = [({"ct"}, {"mc"}), ({"ct", "mc"}, {"mi_idx"}),
             ({"ct", "mc", "mi_idx"}, {"it"}), ({"ct", "it", "mc", "mi_idx"}, {"t"})]
    total = sum(edge_weight(a, b, ALL_1A, pg) for a, b in steps)
    assert total == 17308 - 110


def test_last_join_is_free(pg):
    assert edge_weight({"ct", "it", "mc", "mi_idx"}, {"t"}, ALL_1A, pg) == 0


def test_final_result_cancels_out(pg):
    """B beats A by the same margin under Def. 2 and without the final result."""
    final = pg[key(ALL_1A)]
    a, b = c_out(PLAN_A, pg), c_out(PLAN_B, pg)
    assert b < a
    assert (a - final) - (b - final) == a - b


def test_cross_product_raises(pg):
    with pytest.raises(KeyError):
        c_out(("ct", "t"), pg)                    # no join predicate links ct and t


def test_overlapping_pieces_raise(pg):
    with pytest.raises(ValueError):
        edge_weight({"ct", "mc"}, {"mc"}, ALL_1A, pg)


def test_missing_true_counts_fail_loudly():
    """29a has sub-queries with no true count (step 8): asking for them must fail."""
    with pytest.raises(ValueError):
        load_cards("29a", "true")
    assert load_cards("1a", "true")["ct-it-mc-mi_idx-t"] == 142


def test_show():
    assert show(PLAN_A) == "(((ct ⋈ mc) ⋈ mi_idx) ⋈ it) ⋈ t"


# ---- cross products (used to score PostgreSQL's plans) ---------------------

def test_cross_product_needs_graph():
    import pytest
    from src.core.cost import c_out, load_cards
    pg = load_cards("1a", "pg_est")
    with pytest.raises(KeyError):
        c_out(("ct", "t"), pg)                  # no edge between ct and t


def test_cross_product_is_product_of_parts():
    from src.core.cost import c_out, cross_products, load_cards, size
    from src.core.query_graph import parse_file
    from src.search.dp import JOB_DIR
    g = parse_file(JOB_DIR / "1a.sql")
    pg = load_cards("1a", "pg_est")
    assert size(frozenset({"ct", "t"}), pg, g) == pg["ct"] * pg["t"]
    assert size(frozenset({"ct", "it", "mi_idx"}), pg, g) == pg["ct"] * pg["it-mi_idx"]
    plan = (("ct", "t"), "mc")
    assert cross_products(plan, g) == 1
    assert c_out(plan, pg, g) == pg["ct"] * pg["t"] + pg["ct-mc-t"]
