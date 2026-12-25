"""DP join ordering (DPsub over connected subsets).

Finds the cheapest plan for a query graph under the C_out cost model.
Build note: baseline/build_notes/step5_dp.md

    best[S] = min over valid splits S = S1 | S2 of
              best[S1].cost + best[S2].cost + edge_weight(S1, S2)

A split is valid if S1 and S2 are both connected (so both are in `best`)
and a join predicate links them (no cross products).

Usage:
    python -m src.search.dp 1a                 # one query, PostgreSQL estimates
    python -m src.search.dp                    # all 113 queries
    python -m src.search.dp --source true 1a   # true counts (after step 8)
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass

from src.core.cost import ROOT, Cards, Plan, c_out, edge_weight, load_cards, show
from src.core.query_graph import QueryGraph, parse_file

from src.paths import JOB_DIR


@dataclass
class DPResult:
    plan: Plan
    cost: float          # Def. 4: excludes the final result (what DP minimises)
    c_out: float         # Def. 2: full C_out of the plan (what you report)
    splits: int          # valid splits tried
    seconds: float


def dp(g: QueryGraph, card: Cards) -> DPResult:
    start = time.perf_counter()
    all_tables = frozenset(g.relations)
    edges = g.edges()

    def linked(s1: frozenset[str], s2: frozenset[str]) -> bool:
        """True if any join edge goes between s1 and s2."""
        return any(frozenset((a, b)) in edges for a in s1 for b in s2)

    best: dict[frozenset[str], tuple[float, Plan]] = {}   # the DP table
    splits = 0

    for S in g.connected_subsets():                       # small sets first
        if len(S) == 1:
            best[S] = (0, next(iter(S)))                  # a table: cost 0
            continue

        items = sorted(S)
        first, rest = items[0], items[1:]                 # `first` is always in S1
        for mask in range(2 ** len(rest) - 1):            # every S1; S2 never empty
            S1 = frozenset([first] + [rest[i] for i in range(len(rest)) if mask >> i & 1])
            S2 = S - S1
            if S1 in best and S2 in best and linked(S1, S2):
                splits += 1
                cost = best[S1][0] + best[S2][0] + edge_weight(S1, S2, all_tables, card)
                if S not in best or cost < best[S][0]:
                    best[S] = (cost, (best[S1][1], best[S2][1]))

    cost, plan = best[all_tables]
    return DPResult(plan=plan, cost=cost, c_out=c_out(plan, card),
                    splits=splits, seconds=time.perf_counter() - start)


def job_queries() -> list[str]:
    """The 113 JOB query names, in order: 1a, 1b, ..., 33c."""
    names = [p.stem for p in JOB_DIR.glob("*.sql") if p.stem[0].isdigit()]
    return sorted(names, key=lambda q: (int(q[:-1]), q[-1]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--source", choices=["pg_est", "true"], default="pg_est")
    args = ap.parse_args()

    queries = args.queries or job_queries()
    total = 0.0
    print(f"{'query':>5} {'tables':>6} {'splits':>8} {'seconds':>8} {'C_out':>14}  plan")
    for q in queries:
        g = parse_file(JOB_DIR / f"{q}.sql")
        r = dp(g, load_cards(q, args.source))
        total += r.seconds
        plan = show(r.plan) if len(g.relations) <= 8 else "..."
        print(f"{q:>5} {len(g.relations):>6} {r.splits:>8} {r.seconds:>8.2f} "
              f"{r.c_out:>14,.0f}  {plan}", flush=True)
    print(f"Total search time: {total:.1f}s for {len(queries)} queries")
