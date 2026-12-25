from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from src.estimator.features.bitmaps import N_SAMPLES, bitmap, connect, query_bitmaps, sample_sizes
from src.core.query_graph import parse_file

from src.paths import JOB_DIR as JOB


@pytest.fixture(scope="module")
def db():
    try:
        conn = connect()
    except psycopg.OperationalError:
        pytest.skip("database not running")
    sizes = sample_sizes(conn)
    if "title" not in sizes:
        pytest.skip("run src.estimator.features.bitmaps create first")
    yield conn, sizes
    conn.close()


def test_no_filter_is_all_ones_then_padding(db):
    conn, sizes = db
    bits = bitmap(conn, "kind_type", "kt", [], sizes["kind_type"])
    assert len(bits) == N_SAMPLES
    assert bits[:7] == [1] * 7 and sum(bits) == 7


def test_filters_are_anded(db):
    conn, sizes = db
    a = bitmap(conn, "title", "t", ["t.production_year > 2005"], sizes["title"])
    b = bitmap(conn, "title", "t", ["t.production_year > 2005",
                                    "t.production_year < 2010"], sizes["title"])
    assert 0 < sum(b) < sum(a) < N_SAMPLES
    assert all(y <= x for x, y in zip(a, b))


def test_job_query_has_one_bitmap_per_alias(db):
    conn, sizes = db
    g = parse_file(JOB / "33a.sql")
    bms = query_bitmaps(conn, g, sizes)
    assert set(bms) == set(g.relations)
    assert sum(bms["kt1"]) == 1          # kind IN ('tv series')
