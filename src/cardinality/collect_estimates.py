"""Run the EXPLAIN files and save PostgreSQL's row estimates.

Reads  baseline/explain/<query>/<size>_<aliases>.sql
Writes baseline/cards/<query>.json:

    {"mc-t": {"pg_est": 18564, "true": null}, ...}

"pg_est" is "Plan Rows" of the top plan node. "true" is left as it is
(null until the COUNT(*) step fills it), so re-running is safe.

Usage:
    python -m src.cardinality.collect_estimates            # all queries
    python -m src.cardinality.collect_estimates 1a 2a      # some queries
    DB=imdb python -m src.cardinality.collect_estimates    # database name (default imdb)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psycopg

from src.paths import CARDS_DIR, EXPLAIN_DIR, ROOT


def subset_key(sql_file: Path) -> str:
    """'3_mc-mi_idx-t.sql' -> 'mc-mi_idx-t'."""
    return sql_file.stem.split("_", 1)[1]


def collect(conn: psycopg.Connection, query: str) -> dict:
    out_path = CARDS_DIR / f"{query}.json"
    cards = json.loads(out_path.read_text()) if out_path.exists() else {}
    files = sorted(EXPLAIN_DIR.joinpath(query).glob("*.sql"),
                   key=lambda p: (int(p.stem.split("_", 1)[0]), p.stem))
    with conn.cursor() as cur:
        for f in files:
            cur.execute(f.read_text())
            plan = cur.fetchone()[0][0]["Plan"]
            entry = cards.setdefault(subset_key(f), {"pg_est": None, "true": None})
            entry["pg_est"] = plan["Plan Rows"]
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(cards, indent=1) + "\n")
    return cards


if __name__ == "__main__":
    queries = sys.argv[1:] or sorted(
        (d.name for d in EXPLAIN_DIR.iterdir() if d.is_dir()),
        key=lambda q: (int(q[:-1]), q[-1]))
    with psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        print(f"PostgreSQL {version}, {len(queries)} queries")
        total, t0 = 0, time.time()
        for q in queries:
            t = time.time()
            n = len(collect(conn, q))
            total += n
            print(f"{q:>4}: {n:>6} sub-queries  {time.time() - t:6.1f}s", flush=True)
        print(f"Done: {total} sub-queries in {time.time() - t0:.0f}s")
