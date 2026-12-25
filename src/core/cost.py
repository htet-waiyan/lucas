"""C_out cost model (Haffner and Dittrich 2023, Section 5.1).

C_out = the sum of the row counts of all intermediate results.
Reading a base table is free.

A plan is a nested tuple: a string is a table alias, a pair is a join.

    "ct"                                       # a table
    ("ct", "mc")                               # ct JOIN mc
    (((("ct", "mc"), "mi_idx"), "it"), "t")    # left-deep plan
    (("ct", "mc"), (("it", "mi_idx"), "t"))    # bushy plan

A cardinality source `card` maps a key (sorted aliases joined by "-",
e.g. "ct-mc") to a row count. Build one from a cards file with
load_cards(query, source).

Usage:
    python -m src.core.cost 1a
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Iterable, Mapping, Union

Plan = Union[str, tuple["Plan", "Plan"]]
Cards = Mapping[str, float]

from src.paths import CARDS_DIR, ROOT


def load_cards(query: str, source: str = "pg_est") -> dict[str, float]:
    """Read baseline/cards/<query>.json and pick one source: "pg_est" or "true"."""
    cards = json.loads((CARDS_DIR / f"{query}.json").read_text())
    out = {k: v[source] for k, v in cards.items()}
    missing = [k for k, v in out.items() if v is None]
    if missing:
        raise ValueError(f"{query}: no '{source}' value for {len(missing)} "
                         f"sub-queries (e.g. {missing[0]})")
    return out


def key(aliases: Iterable[str]) -> str:
    """Same key format as the cards files: sorted aliases joined by '-'."""
    return "-".join(sorted(aliases))


def tables(plan: Plan) -> frozenset[str]:
    """All table aliases in a plan."""
    if isinstance(plan, str):
        return frozenset([plan])
    left, right = plan
    return tables(left) | tables(right)


def components(aliases: frozenset[str], graph) -> list[frozenset[str]]:
    """Split a set of aliases into its connected parts (using the query graph)."""
    left, parts = set(aliases), []
    while left:
        start = left.pop()
        part, stack = {start}, [start]
        while stack:
            for n in graph.neighbours(stack.pop()) & left:
                left.discard(n)
                part.add(n)
                stack.append(n)
        parts.append(frozenset(part))
    return parts


def size(aliases: frozenset[str], card: Cards, graph=None) -> float:
    """Row count of the sub-query over these aliases.

    Connected sets are in the cards file. A disconnected set (a cross
    product) has no predicate between its parts, so its size is the
    product of the sizes of its connected parts. This is exact for true
    counts. It needs the query graph, so pass `graph` to allow it.
    """
    k = key(aliases)
    if k in card or graph is None:
        return card[k]                        # KeyError if missing and no graph
    result = 1.0
    for part in components(aliases, graph):
        result *= card[key(part)]
    return result


def c_out(plan: Plan, card: Cards, graph=None) -> float:
    """Def. 2. Total cost of a plan: |T| + C_out(T1) + C_out(T2), tables cost 0.

    Without `graph`: raises KeyError if the plan joins two pieces that no
    join predicate links (a cross product). DP and A* never make one.
    With `graph` (the query graph): a cross product is scored as the
    product of its parts (see size()). Use this for PostgreSQL's plans.
    """
    if isinstance(plan, str):                 # T is a table
        return 0
    left, right = plan                        # T = T1 JOIN T2
    return (size(tables(plan), card, graph)
            + c_out(left, card, graph) + c_out(right, card, graph))


def cross_products(plan: Plan, graph) -> int:
    """How many joins in the plan have no join predicate between their two sides."""
    if isinstance(plan, str):
        return 0
    left, right = plan
    edges = graph.edges()
    linked = any(frozenset((a, b)) in edges for a in tables(left) for b in tables(right))
    return (not linked) + cross_products(left, graph) + cross_products(right, graph)


def edge_weight(s1: Iterable[str], s2: Iterable[str],
                all_tables: Iterable[str], card: Cards) -> float:
    """Def. 4. Cost of one join that merges pieces s1 and s2.

    The same as |s1 JOIN s2|, except the last join (the one that creates
    all the tables) costs 0. Use this inside DP and A*. Plans that are
    optimal under Def. 4 are also optimal under Def. 2.
    """
    s1, s2 = frozenset(s1), frozenset(s2)
    if s1 & s2:
        raise ValueError(f"pieces overlap: {sorted(s1 & s2)}")
    merged = s1 | s2
    if merged == frozenset(all_tables):
        return 0
    return card[key(merged)]


def show(plan: Plan) -> str:
    """Readable form: (((ct ⋈ mc) ⋈ mi_idx) ⋈ it) ⋈ t."""
    if isinstance(plan, str):
        return plan
    left, right = plan
    l = show(left) if isinstance(left, str) else f"({show(left)})"
    r = show(right) if isinstance(right, str) else f"({show(right)})"
    return f"{l} ⋈ {r}"


if __name__ == "__main__":
    query = sys.argv[1] if len(sys.argv) > 1 else "1a"
    if query != "1a":
        sys.exit("The demo plans are for 1a only.")
    pg = load_cards(query, "pg_est")
    demo = {
        "A (left-deep)": (((("ct", "mc"), "mi_idx"), "it"), "t"),
        "B (left-deep)": (((("it", "mi_idx"), "mc"), "ct"), "t"),
        "C (bushy)": (("ct", "mc"), (("it", "mi_idx"), "t")),
    }
    for name, plan in demo.items():
        print(f"{name:14} {c_out(plan, pg):>8,.0f}   {show(plan)}")
