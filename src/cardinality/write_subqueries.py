"""Write one SQL file per connected sub-query of a JOB query.

  explain mode: EXPLAIN (FORMAT JSON) SELECT * ...   (PostgreSQL estimates, fast)
  count mode:   SELECT COUNT(*) ...                  (true cardinalities, slow)

Files go to baseline/<mode>/<query>/, named <size>_<aliases>.sql,
for example baseline/explain/1a/2_mc-t.sql.

Usage:
    python -m src.cardinality.write_subqueries data/join_order_benchmark/1a.sql
    python -m src.cardinality.write_subqueries --mode count data/join_order_benchmark/1a.sql
"""

from __future__ import annotations

import argparse
from pathlib import Path

from src.core.query_graph import parse_file

from src.paths import ROOT


def subset_name(aliases) -> str:
    return f"{len(aliases)}_{'-'.join(sorted(aliases))}"


def write_subqueries(query_path: Path, mode: str = "explain") -> list[Path]:
    g = parse_file(query_path)
    out_dir = ROOT / "baseline" / mode / g.name
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for s in g.connected_subsets():
        sql = g.explain_sql(s) if mode == "explain" else g.subquery_sql(s)
        path = out_dir / f"{subset_name(s)}.sql"
        path.write_text(sql + "\n")
        written.append(path)
    return written


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="+", type=Path)
    ap.add_argument("--mode", choices=["explain", "count"], default="explain")
    args = ap.parse_args()
    for q in args.queries:
        files = write_subqueries(q, args.mode)
        print(f"{q.stem}: wrote {len(files)} files to {files[0].parent.relative_to(ROOT)}")
