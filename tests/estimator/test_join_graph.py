from pathlib import Path

from src.estimator.data.join_graph import build_join_graph, neighbours, query_files

from src.paths import JOB_DIR as JOB


def test_reads_only_query_files():
    names = {p.stem for p in query_files(JOB)}
    assert "schema" not in names and "fkindexes" not in names
    assert len(names) == 113


def test_graph_shape():
    g = build_join_graph(JOB)
    assert len(g["tables"]) == 21
    assert len(g["edges"]) == 53
    assert neighbours(g, "keyword") == {"movie_keyword"}
    assert "title" in neighbours(g, "movie_companies")
    assert all(e["table_a"] != e["table_b"] for e in g["edges"])
