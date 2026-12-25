"""PostgreSQL's own join order (baseline step 7).

Build note: baseline/build_notes/step7_pg_plan.md

Part A (needs the database): run EXPLAIN (FORMAT JSON) on each original
JOB query and save the raw output to baseline/pg_plans/<query>.json.

Part B (files only): convert the EXPLAIN tree into a plan tuple, the same
format DP and A* return, and score it with C_out.

Usage:
    python -m src.search.pg_plan collect            # Part A, all 113 queries
    python -m src.search.pg_plan collect 1a 2a      # Part A, some queries
    python -m src.search.pg_plan score              # Part B, PostgreSQL estimates
    python -m src.search.pg_plan score --source true   # Part B, true counts (after step 8)
    DB=imdb python -m src.search.pg_plan collect    # database name (default imdb)
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path

from src.core.cost import ROOT, Plan, c_out, cross_products, load_cards, show
from src.core.query_graph import parse_file

from src.paths import JOB_DIR, PLANS_DIR

# Settings used for every EXPLAIN. Everything else stays at its default.
SETTINGS = {"max_parallel_workers_per_gather": "0"}


def job_queries() -> list[str]:
    """The 113 JOB query names, in order: 1a, 1b, ..., 33c."""
    names = [p.stem for p in JOB_DIR.glob("*.sql") if p.stem[0].isdigit()]
    return sorted(names, key=lambda q: (int(q[:-1]), q[-1]))


# ---------------------------------------------------------------- Part A

def collect(conn, query: str) -> Path:
    """Run EXPLAIN on the original JOB query and save the raw JSON."""
    sql = (JOB_DIR / f"{query}.sql").read_text().strip().rstrip(";")
    with conn.cursor() as cur:
        for name, value in SETTINGS.items():
            cur.execute(f"SET {name} = {value}")
        cur.execute("EXPLAIN (FORMAT JSON) " + sql)
        result = cur.fetchone()[0]
    PLANS_DIR.mkdir(parents=True, exist_ok=True)
    out = PLANS_DIR / f"{query}.json"
    out.write_text(json.dumps(result, indent=1) + "\n")
    return out


# ---------------------------------------------------------------- Part B

def load_plan_json(query: str) -> dict:
    """The top plan node of baseline/pg_plans/<query>.json."""
    return json.loads((PLANS_DIR / f"{query}.json").read_text())[0]["Plan"]


def to_plan(node: dict) -> Plan:
    """EXPLAIN JSON node -> plan tuple (same format as DP and A*).

    - a node with an "Alias" is a table: return the alias and stop
      (a Bitmap Heap Scan has a Bitmap Index Scan child; ignore it)
    - a node with 2 children is a join: return (left, right)
    - a node with 1 child is a wrapper (Aggregate, Hash, Sort, ...): skip it
    """
    if "Alias" in node:
        return node["Alias"]
    children = node.get("Plans", [])
    if len(children) == 2:
        return (to_plan(children[0]), to_plan(children[1]))
    if len(children) == 1:
        return to_plan(children[0])
    raise ValueError(f"unexpected node: {node['Node Type']} "
                     f"with {len(children)} children and no alias")


def leaves(plan: Plan) -> list[str]:
    """All table aliases in a plan, with repeats (tables() drops repeats)."""
    if isinstance(plan, str):
        return [plan]
    return leaves(plan[0]) + leaves(plan[1])


def is_left_deep(plan: Plan) -> bool:
    """True if every join has a single table as its right child."""
    if isinstance(plan, str):
        return True
    left, right = plan
    return isinstance(right, str) and is_left_deep(left)


def check_plan(plan: Plan, aliases: set[str]) -> None:
    """Every table of the query appears exactly once."""
    found = leaves(plan)
    if sorted(found) != sorted(aliases):
        raise ValueError(f"plan tables {sorted(found)} != query tables {sorted(aliases)}")


@dataclass
class PGResult:
    query: str
    plan: Plan
    n_tables: int
    geqo: bool           # 12 or more tables: PostgreSQL used GEQO (its GA)
    left_deep: bool
    cross: int           # joins with no join predicate (cross products)
    pg_cost: float       # PostgreSQL's own "Total Cost" (its units, not C_out)
    c_out: float         # cross products scored as the product of their parts


def score(query: str, source: str = "pg_est", geqo_threshold: int = 12) -> PGResult:
    node = load_plan_json(query)
    plan = to_plan(node)
    g = parse_file(JOB_DIR / f"{query}.sql")
    aliases = set(g.relations)
    check_plan(plan, aliases)
    cost = c_out(plan, load_cards(query, source), graph=g)
    return PGResult(query, plan, len(aliases), len(aliases) >= geqo_threshold,
                    is_left_deep(plan), cross_products(plan, g), node["Total Cost"], cost)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("part", choices=["collect", "score"])
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--source", choices=["pg_est", "true"], default="pg_est")
    args = ap.parse_args()
    queries = args.queries or job_queries()

    if args.part == "collect":
        import psycopg
        with psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            print(f"PostgreSQL {version}, {len(queries)} queries, settings {SETTINGS}")
            for q in queries:
                collect(conn, q)
            print(f"Saved {len(queries)} plans to {PLANS_DIR.relative_to(ROOT)}/")
    else:
        print(f"{'query':>5} {'tables':>6} {'geqo':>5} {'left-deep':>10} {'cross':>6} "
              f"{'pg_cost':>12} {'C_out':>14}  plan")
        for q in queries:
            r = score(q, args.source)
            plan = show(r.plan) if r.n_tables <= 8 else "..."
            print(f"{q:>5} {r.n_tables:>6} {'yes' if r.geqo else 'no':>5} "
                  f"{'yes' if r.left_deep else 'no':>10} {r.cross:>6} "
                  f"{r.pg_cost:>12,.0f} {r.c_out:>14,.0f}  {plan}",
                  flush=True)
