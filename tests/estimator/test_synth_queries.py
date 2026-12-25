import pytest

from src.core.query_graph import parse_query
from src.estimator.data.synth_queries import DATA_DIR, like_pattern, load_generator, lit

pytestmark = pytest.mark.skipif(not (DATA_DIR / "value_pools.json").exists(),
                                reason="run src.estimator.data.value_pools first")


def test_queries_parse_and_are_connected():
    gen = load_generator(seed=1)
    qs = gen.generate(300, 1, 10)
    assert len(qs) == len(set(qs)) == 300
    for sql in qs:
        g = parse_query(sql)
        assert 1 <= len(g.relations) <= 10
        assert g.is_connected(frozenset(g.relations))


def test_same_seed_same_queries():
    assert load_generator(seed=3).generate(50) == load_generator(seed=3).generate(50)


def test_helpers():
    assert lit("O'Brien") == "'O''Brien'"
    assert lit(2005) == "2005"
    import random
    p = like_pattern(random.Random(0), "Robert Downey Jr.")
    assert p.strip("%") in {"Robert", "Downey"}
