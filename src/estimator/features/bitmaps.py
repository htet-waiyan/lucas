"""Sample bitmaps for the MSCN table module.

Step 1 (once): take a fixed random sample of up to N rows from each table and
store it in PostgreSQL as samples.<table>, with a column sample_idx = 0..N-1.
Tables with fewer than N rows are copied whole. The sampled ids are saved to
a JSON file, so the same samples can be rebuilt later (--from-ids).

Step 2 (per query, per table): bit i = 1 if sample row i passes ALL of that
table's filters in the query; joins are ignored. No filters -> 1 for every
sample row. Positions past the table's sample size stay 0 (padding).
The filters run in PostgreSQL itself, using the query's own alias, e.g.
    SELECT sample_idx FROM samples.title AS t WHERE t.production_year > 2005
so LIKE, IN, NULL etc. behave exactly as in the real query.

Usage:
    python -m src.estimator.features.bitmaps create data/synthetic_query/sample_ids.json      # new samples
    python -m src.estimator.features.bitmaps create data/synthetic_query/sample_ids.json --from-ids
    python -m src.estimator.features.bitmaps show data/join_order_benchmark/1a.sql            # print bitmaps
"""

from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

from src.estimator.data.join_graph import build_join_graph
from src.core.query_graph import QueryGraph, parse_file

from src.paths import JOB_DIR
SCHEMA = "samples"
N_SAMPLES = 1000


def connect():
    import psycopg
    return psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True)


# ---------------------------------------------------------------- step 1

def choose_ids(conn, table: str, n: int, rng: random.Random) -> list[int]:
    """n random ids from the table (all ids if it has n rows or fewer), sorted."""
    ids = [r[0] for r in conn.execute(f"SELECT id FROM {table}").fetchall()]
    return sorted(ids if len(ids) <= n else rng.sample(ids, n))


def store_sample(conn, table: str, ids: list[int]) -> None:
    """Create samples.<table>: the rows with these ids, sample_idx in id order."""
    conn.execute(f"DROP TABLE IF EXISTS {SCHEMA}.{table}")
    conn.execute(
        f"CREATE TABLE {SCHEMA}.{table} AS "
        f"SELECT (row_number() OVER (ORDER BY id) - 1)::int AS sample_idx, * "
        f"FROM {table} WHERE id = ANY(%s)", (ids,))


def create_samples(ids_path: Path, n: int = N_SAMPLES, seed: int = 0,
                   from_ids: bool = False) -> None:
    tables = build_join_graph(JOB_DIR)["tables"]
    with connect() as conn:
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        if from_ids:
            all_ids = json.loads(ids_path.read_text())["ids"]
        else:
            rng = random.Random(seed)
            all_ids = {t: choose_ids(conn, t, n, rng) for t in tables}
            ids_path.parent.mkdir(parents=True, exist_ok=True)
            ids_path.write_text(json.dumps({"n": n, "seed": seed, "ids": all_ids}))
        for t in tables:
            store_sample(conn, t, all_ids[t])
            print(f"  {SCHEMA}.{t}: {len(all_ids[t])} rows", flush=True)


# ---------------------------------------------------------------- step 2

def sample_sizes(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
        (SCHEMA,)).fetchall()
    return {t: conn.execute(f"SELECT count(*) FROM {SCHEMA}.{t}").fetchone()[0]
            for (t,) in rows}


def bitmap(conn, table: str, alias: str, filters: list[str], size: int,
           n: int = N_SAMPLES) -> list[int]:
    """Bitmap of length n for one table of a query."""
    bits = [0] * n
    if not filters:
        for i in range(size):
            bits[i] = 1
        return bits
    sql = (f"SELECT sample_idx FROM {SCHEMA}.{table} AS {alias} "
           f"WHERE {' AND '.join(filters)}")
    for (i,) in conn.execute(sql).fetchall():
        bits[i] = 1
    return bits


def query_bitmaps(conn, g: QueryGraph, sizes: dict[str, int],
                  n: int = N_SAMPLES) -> dict[str, list[int]]:
    """{alias: bitmap} for every table in the query."""
    return {a: bitmap(conn, t, a, g.filters.get(a, []), sizes[t], n)
            for a, t in g.relations.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("ids", type=Path)
    c.add_argument("--n", type=int, default=N_SAMPLES)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--from-ids", action="store_true", help="rebuild from the saved ids")
    s = sub.add_parser("show")
    s.add_argument("sql_file", type=Path)
    args = ap.parse_args()

    if args.cmd == "create":
        create_samples(args.ids, args.n, args.seed, args.from_ids)
    else:
        g = parse_file(args.sql_file)
        with connect() as conn:
            sizes = sample_sizes(conn)
            for a, bits in query_bitmaps(conn, g, sizes).items():
                print(f"  {a:8} {g.relations[a]:16} {sum(bits):4} / {sizes[g.relations[a]]} "
                      f"rows pass   filters: {g.filters.get(a, [])}")
