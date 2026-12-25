from pathlib import Path

import pytest

from src.core.query_graph import parse_file

from src.paths import JOB_DIR as JOB
QUERIES = sorted(p for p in JOB.glob("*.sql") if p.stem[0].isdigit())


def test_all_113_queries_present():
    assert len(QUERIES) == 113


def test_1a_graph():
    g = parse_file(JOB / "1a.sql")
    assert g.relations == {
        "ct": "company_type", "it": "info_type", "mc": "movie_companies",
        "mi_idx": "movie_info_idx", "t": "title",
    }
    assert len(g.joins) == 5
    assert g.edges() == {
        frozenset(e) for e in [("ct", "mc"), ("t", "mc"), ("t", "mi_idx"),
                               ("mc", "mi_idx"), ("it", "mi_idx")]
    }
    assert len(g.filters["mc"]) == 2
    assert set(g.filters) == {"ct", "it", "mc"}
    assert g.neighbours("mi_idx") == {"t", "mc", "it"}


def test_1a_connected_subsets():
    g = parse_file(JOB / "1a.sql")
    subsets = g.connected_subsets()
    assert len(subsets) == 19
    assert frozenset({"ct", "mc"}) in subsets
    assert frozenset({"ct", "t"}) not in subsets      # no edge: cross product
    assert all(g.is_connected(s) for s in subsets)


def test_subquery_only_uses_its_aliases():
    g = parse_file(JOB / "1a.sql")
    sql = g.subquery_sql({"ct", "mc"})
    assert "title" not in sql and "info_type" not in sql
    assert "ct.id = mc.company_type_id" in sql
    assert "ct.kind = 'production companies'" in sql


@pytest.mark.parametrize("path", QUERIES, ids=lambda p: p.stem)
def test_every_query_parses_and_is_connected(path):
    g = parse_file(path)
    assert 4 <= len(g.relations) <= 17
    assert g.joins
    assert g.is_connected(frozenset(g.relations))


# ---- implied joins (equivalence classes) ---------------------------------

def test_1a_has_no_implied_joins():
    """1a already writes all three equalities on the movie id."""
    assert parse_file(JOB / "1a.sql").implied == []


def test_32a_implied_join():
    """t1.id = mk.movie_id and ml.movie_id = t1.id imply mk.movie_id = ml.movie_id."""
    g = parse_file(JOB / "32a.sql")
    assert [j.sql() for j in g.implied] == ["mk.movie_id = ml.movie_id"]
    assert frozenset({"mk", "ml"}) in g.edges()
    assert len(g.connected_subsets()) == 32           # 24 without the implied edge


def test_different_columns_give_no_implied_join():
    """ct.id = mc.company_type_id and t.id = mc.movie_id: different columns of mc."""
    g = parse_file(JOB / "1a.sql")
    assert frozenset({"ct", "t"}) not in g.edges()


def test_implied_join_only_added_when_needed():
    g = parse_file(JOB / "32a.sql")
    without_t1 = g.subquery_sql({"k", "mk", "ml"})
    assert "mk.movie_id = ml.movie_id" in without_t1
    with_t1 = g.subquery_sql({"mk", "ml", "t1"})
    assert "mk.movie_id = ml.movie_id" not in with_t1   # follows through t1.id
    assert "t1.id = mk.movie_id" in with_t1 and "ml.movie_id = t1.id" in with_t1
