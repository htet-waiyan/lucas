import json
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from src.estimator.features.bitmaps import connect, query_bitmaps, sample_sizes
from src.estimator.features.featurize import SPEC_PATH, load_spec, featurize, parse_filter
from src.estimator.data.join_graph import query_files
from src.core.query_graph import parse_file, parse_query

from src.paths import JOB_DIR as JOB, ROOT, SYNTH_DIR

SYNTH = SYNTH_DIR / "queries.jsonl"


@pytest.fixture(scope="module")
def env():
    if not (ROOT / SPEC_PATH).exists():
        pytest.skip("run src.estimator.features.featurize spec first")
    try:
        conn = connect()
    except psycopg.OperationalError:
        pytest.skip("database not running")
    yield conn, sample_sizes(conn), load_spec(ROOT / SPEC_PATH)
    conn.close()


def test_dims(env):
    _, _, spec = env
    assert (spec.table_dim, spec.join_dim, spec.pred_dim) == (1021, 53, 36)


def test_parse_filter_rules(env):
    _, _, spec = env
    rel = {"t": "title", "mc": "movie_companies"}
    lo, hi = spec.int_ranges["title.production_year"]
    [p] = parse_filter("t.production_year > 2005", rel, spec)
    assert p.op == ">" and p.value == pytest.approx((2005 - lo) / (hi - lo))
    a, b = parse_filter("t.production_year BETWEEN 2005 AND 2008", rel, spec)
    assert (a.op, b.op) == (">=", "<=") and a.value < b.value
    assert parse_filter("mc.note NOT LIKE '%x%'", rel, spec)[0].op == "NOT LIKE"
    assert parse_filter("mc.note IS NOT NULL", rel, spec)[0].op == "IS NOT NULL"
    assert parse_filter("(mc.note LIKE '%a%' OR mc.note LIKE '%b%')", rel, spec)[0].op == "OR"
    assert parse_filter("t.title = 'x'", rel, spec)[0].value == 0.0


def test_all_job_queries_and_subqueries(env):
    conn, sizes, spec = env
    for path in query_files(JOB):
        g = parse_file(path)
        bms = query_bitmaps(conn, g, sizes)
        f = featurize(g, bms, spec)
        assert f.tables.shape[0] == len(g.relations)
        assert f.joins.sum() == f.joins.shape[0]          # exactly one 1 per row
        for s in g.connected_subsets(min_size=2)[:200]:
            fs = featurize(g, bms, spec, s)
            assert fs.tables.shape[0] == len(s) and fs.joins.shape[0] >= len(s) - 1


def test_synthetic_queries(env):
    conn, sizes, spec = env
    with SYNTH.open() as f:
        rows = [json.loads(next(f)) for _ in range(500)]
    for r in rows:
        g = parse_query(r["sql"], r["id"])
        fs = featurize(g, query_bitmaps(conn, g, sizes), spec)
        assert fs.joins.shape[0] == len(g.relations) - 1  # tree: one join per added table
