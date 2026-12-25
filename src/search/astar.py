"""Bottom-up A* join ordering with h_zero (Haffner and Dittrich 2023).

Learning note: baseline/build_notes/dp_and_astar_explained.md (Part 2).

  state  = all pieces so far (a frozenset of frozensets of table aliases)
  start  = every table on its own
  goal   = one piece with all tables
  move   = join two pieces that a join edge links (no cross products)
  g      = cost so far; each move adds edge_weight (Def. 4: last join is free)
  h      = 0 (h_zero), so A* always expands the smallest g (like Dijkstra)

Usage:
    python -m src.search.astar 1a                  # one query, PostgreSQL estimates
    python -m src.search.astar                     # all 113 queries
    python -m src.search.astar --check-dp          # also run DP and compare C_out
    python -m src.search.astar --max-expansions 2000000 29a
"""

from __future__ import annotations

import argparse
import heapq
import itertools
import time
from dataclasses import dataclass
from typing import Optional

from src.core.cost import Cards, Plan, c_out, edge_weight, load_cards, show
from src.search.dp import JOB_DIR, dp, job_queries
from src.core.query_graph import QueryGraph, parse_file

Piece = frozenset          # frozenset[str]: tables already joined together
State = frozenset          # frozenset[Piece]: all pieces so far


@dataclass
class AStarResult:
    plan: Optional[Plan]   # None if the search hit its limit
    cost: float            # Def. 4 (what A* minimises)
    c_out: float           # Def. 2 (what you report)
    expanded: int          # states taken out of the open list and expanded
    created: int           # states added to the open list
    seconds: float
    finished: bool


def h_zero(state: State) -> float:
    return 0


def astar(g: QueryGraph, card: Cards, h=h_zero,
          max_expansions: int = 5_000_000) -> AStarResult:
    t0 = time.perf_counter()
    all_tables = frozenset(g.relations)
    edges = [tuple(e) for e in g.edges()]

    start: State = frozenset(frozenset([t]) for t in all_tables)
    best_g: dict[State, float] = {start: 0}
    # How each state was reached on its cheapest path: (parent, piece1, piece2).
    came_from: dict[State, tuple[State, Piece, Piece]] = {}

    counter = itertools.count()                   # tie-breaker for equal f
    open_list = [(h(start), next(counter), 0, start)]   # (f, tie, g, state)
    expanded = created = 0

    while open_list:
        _, _, g_now, state = heapq.heappop(open_list)
        if g_now > best_g[state]:                 # outdated copy: skip
            continue
        if len(state) == 1:                       # goal taken out: stop
            plan = _build_plan(state, start, came_from)
            return AStarResult(plan, g_now, c_out(plan, card), expanded, created,
                               time.perf_counter() - t0, True)
        if expanded >= max_expansions:
            break
        expanded += 1

        piece_of = {t: p for p in state for t in p}
        for a, b in edges:                        # one move per edge
            pa, pb = piece_of[a], piece_of[b]
            if pa is pb:                          # already in the same piece
                continue
            new_state = (state - {pa, pb}) | {pa | pb}
            new_g = g_now + edge_weight(pa, pb, all_tables, card)
            if new_state in best_g and new_g >= best_g[new_state]:
                continue                          # duplicate, not cheaper
            best_g[new_state] = new_g
            came_from[new_state] = (state, pa, pb)
            heapq.heappush(open_list, (new_g + h(new_state), next(counter), new_g, new_state))
            created += 1

    return AStarResult(None, float("inf"), float("inf"), expanded, created,
                       time.perf_counter() - t0, False)


def _build_plan(goal: State, start: State, came_from) -> Plan:
    """Walk back from the goal to the start, then replay the joins as a plan."""
    steps = []
    state = goal
    while state != start:
        parent, pa, pb = came_from[state]
        steps.append((pa, pb))
        state = parent
    plan_of: dict[Piece, Plan] = {p: next(iter(p)) for p in start}
    for pa, pb in reversed(steps):
        plan_of[pa | pb] = (plan_of[pa], plan_of[pb])
    return plan_of[next(iter(goal))]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--source", choices=["pg_est", "true"], default="pg_est")
    ap.add_argument("--max-expansions", type=int, default=5_000_000)
    ap.add_argument("--check-dp", action="store_true", help="compare C_out with DP")
    args = ap.parse_args()

    queries = args.queries or job_queries()
    mismatches, unfinished, total = [], [], 0.0
    print(f"{'query':>5} {'tables':>6} {'expanded':>10} {'created':>10} {'seconds':>8} "
          f"{'C_out':>14}{'  DP':>8}  plan")
    for q in queries:
        g = parse_file(JOB_DIR / f"{q}.sql")
        card = load_cards(q, args.source)
        r = astar(g, card, max_expansions=args.max_expansions)
        total += r.seconds
        check = ""
        if args.check_dp and r.finished:
            ok = dp(g, card).c_out == r.c_out
            check = "same" if ok else "DIFF"
            if not ok:
                mismatches.append(q)
        if not r.finished:
            unfinished.append(q)
        plan = show(r.plan) if r.finished and len(g.relations) <= 8 else ("..." if r.finished else "LIMIT")
        print(f"{q:>5} {len(g.relations):>6} {r.expanded:>10,} {r.created:>10,} {r.seconds:>8.2f} "
              f"{r.c_out:>14,.0f}{check:>8}  {plan}", flush=True)
    print(f"Total search time: {total:.1f}s for {len(queries)} queries")
    if unfinished:
        print(f"Hit the expansion limit: {unfinished}")
    if args.check_dp:
        print(f"Differences from DP: {mismatches or 'none'}")
