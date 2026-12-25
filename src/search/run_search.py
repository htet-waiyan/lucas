"""Run DP or A* with one cardinality source and save every plan (baseline step 9, part A).

Build note: baseline/build_notes/step9_results.md

Writes baseline/results/<method>_<source>.json:

    {"_meta": {"method": "dp", "source": "pg_est", "date": "...", ...},
     "6a": {"plan": [["ci", [["k", "mk"], "t"]], "n"], "c_out_search": 235,
            "seconds": 0.0004, "tables": 5}, ...}

"c_out_search" is the cost under the numbers used for the search: what the
method *thought* the plan would cost. Step 9 part B scores it with true counts.

Queries with a missing value for the source (e.g. 29a and 29c for "true")
are skipped and listed in "_meta".

Usage:
    python -m src.search.run_search dp --source pg_est
    python -m src.search.run_search astar --source true
    python -m src.search.run_search dp --source true 1a 6a     # some queries
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from src.search.astar import astar
from src.core.cost import ROOT, Plan, load_cards
from src.search.dp import JOB_DIR, dp, job_queries
from src.core.query_graph import parse_file

from src.paths import RESULTS_DIR


def plan_to_json(plan: Plan):
    """("a", ("b", "c")) -> ["a", ["b", "c"]]  (JSON has no tuples)."""
    return plan if isinstance(plan, str) else [plan_to_json(plan[0]), plan_to_json(plan[1])]


def plan_from_json(x) -> Plan:
    """["a", ["b", "c"]] -> ("a", ("b", "c"))."""
    return x if isinstance(x, str) else (plan_from_json(x[0]), plan_from_json(x[1]))


def results_path(method: str, source: str) -> Path:
    return RESULTS_DIR / f"{method}_{source}.json"


def load_results(method: str, source: str) -> dict:
    """Saved results without "_meta", with plans turned back into tuples."""
    data = json.loads(results_path(method, source).read_text())
    data.pop("_meta", None)
    for r in data.values():
        r["plan"] = plan_from_json(r["plan"])
    return data


def run(method: str, source: str, queries: list[str]) -> dict:
    out = {}
    skipped = []
    for q in queries:
        try:
            card = load_cards(q, source)
        except ValueError:                      # a missing value (e.g. no true count)
            skipped.append(q)
            continue
        g = parse_file(JOB_DIR / f"{q}.sql")
        if method == "dp":
            r = dp(g, card)
            entry = {"plan": plan_to_json(r.plan), "c_out_search": r.c_out,
                     "seconds": r.seconds, "tables": len(g.relations)}
        else:
            r = astar(g, card)
            if not r.finished:
                raise RuntimeError(f"{q}: A* hit its expansion limit")
            entry = {"plan": plan_to_json(r.plan), "c_out_search": r.c_out,
                     "seconds": r.seconds, "tables": len(g.relations),
                     "expanded": r.expanded, "created": r.created}
        out[q] = entry
    meta = {"method": method, "source": source,
            "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "queries": len(out), "skipped": skipped,
            "total_seconds": round(sum(e["seconds"] for e in out.values()), 3)}
    return {"_meta": meta, **out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("method", choices=["dp", "astar"])
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--source", choices=["pg_est", "true"], default="pg_est")
    args = ap.parse_args()

    result = run(args.method, args.source, args.queries or job_queries())
    path = results_path(args.method, args.source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1) + "\n")
    m = result["_meta"]
    print(f"{args.method} + {args.source}: {m['queries']} queries in {m['total_seconds']}s "
          f"-> {path.relative_to(ROOT)}")
    if m["skipped"]:
        print(f"Skipped (missing {args.source} values): {', '.join(m['skipped'])}")
