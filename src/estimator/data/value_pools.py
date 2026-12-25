"""Collect real column values for synthetic query filters (run once).

Which columns: the ones JOB filters on (23 columns, found from the queries).
Filters on key columns (ids) are rare in JOB and say little, so we skip them.

For each column we save:
  - type:   "text" or "int" (from the database)
  - values: up to N values from random rows (NULLs skipped). Values are taken
            from rows, not as distinct values, so common values appear more
            often, as in the data. This is how MSCN picks filter values.

Usage:
    python -m src.estimator.data.value_pools data/synthetic_query/value_pools.json
    python -m src.estimator.data.value_pools out.json --n 1000
    DB=imdb python -m src.estimator.data.value_pools out.json
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import sqlglot
from sqlglot import exp

from src.estimator.data.join_graph import query_files
from src.core.query_graph import parse_file

from src.paths import JOB_DIR


def job_filter_columns(job_dir: str | Path = JOB_DIR) -> dict[str, list[str]]:
    """{table: [columns]} for every column used in a JOB filter."""
    out: dict[str, set[str]] = {}
    for path in query_files(job_dir):
        g = parse_file(path)
        for alias, preds in g.filters.items():
            for p in preds:
                for c in sqlglot.parse_one(p, read="postgres").find_all(exp.Column):
                    out.setdefault(g.relations[alias], set()).add(c.name)
    return {t: sorted(cs) for t, cs in sorted(out.items())}


def column_type(conn, table: str, column: str) -> str:
    row = conn.execute(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_name = %s AND column_name = %s", (table, column)).fetchone()
    if row is None:
        raise ValueError(f"no column {table}.{column}")
    return "int" if row[0] in ("integer", "bigint", "smallint") else "text"


def sample_values(conn, table: str, column: str, n: int) -> list:
    sql = (f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL "
           f"ORDER BY random() LIMIT {n}")
    return [r[0] for r in conn.execute(sql).fetchall()]


def build_pools(conn, n: int, job_dir: str | Path = JOB_DIR) -> dict:
    conn.execute("SELECT setseed(0.42)")      # same sample on every run
    pools: dict = {}
    for table, cols in job_filter_columns(job_dir).items():
        for col in cols:
            values = sample_values(conn, table, col, n)
            pools.setdefault(table, {})[col] = {"type": column_type(conn, table, col),
                                                "values": values}
            print(f"  {table}.{col}: {len(values)} values", flush=True)
    return pools


if __name__ == "__main__":
    import psycopg

    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=1000, help="values per column")
    args = ap.parse_args()

    with psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True) as conn:
        pools = build_pools(conn, args.n)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pools, indent=1, ensure_ascii=False))
    print(f"Saved to {out}")
