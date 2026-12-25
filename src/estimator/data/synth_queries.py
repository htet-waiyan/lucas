"""Generate synthetic training queries (MSCN-style, extended for full JOB).

One query:
  1. Size: pick the number of tables n uniformly from [min_tables, max_tables].
  2. Tables and joins: start at a random table, then add tables one at a time.
     Each step picks a random join edge from the chosen tables to a new table
     (join graph from src.estimator.data.join_graph). Each table is used at most once, so
     there are no self-joins. Each new table adds exactly one join predicate.
  3. Filters: for each table with filter columns, pick 0..max_filters columns.
     For each column pick an operator (weights follow how often JOB uses it)
     and take values from real rows (value pools from src.estimator.data.value_pools).
     High-cardinality text columns (many distinct values, e.g. title.title,
     name.name) make most queries return 0 rows with '=' or 'IN', so:
       - they use other operator weights (mostly LIKE), and
       - a query has at most max_high_filters filters on them (default 1).
  4. Write SQL in JOB style (JOB aliases, SELECT COUNT(*)), so the same parser
     (src.core.query_graph.parse_query) reads training and test queries.

Duplicates are removed. Queries are NOT run here: labelling (true counts) is
the next step, and it also drops queries with 0 rows.

Usage:
    python -m src.estimator.data.synth_queries data/synthetic_query/queries.jsonl --n 20000
    python -m src.estimator.data.synth_queries out.jsonl --n 1000 --max-tables 8 --seed 1
"""

from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

from src.estimator.data.join_graph import build_join_graph, query_files
from src.core.query_graph import parse_file

from src.paths import JOB_DIR, SYNTH_DIR as DATA_DIR

# Operator weights, roughly following JOB filter counts.
TEXT_OPS = {"=": 30, "IN": 11, "LIKE": 11, "NOT LIKE": 3, "!=": 2,
            "OR": 4, "IS NULL": 2, "IS NOT NULL": 2}
INT_OPS = {"=": 5, ">": 6, "<": 2, "BETWEEN": 3, "IN": 2,
           "IS NULL": 1, "IS NOT NULL": 1}
# For high-cardinality text columns: fewer '=' and 'IN', more LIKE.
HIGH_TEXT_OPS = {"=": 4, "IN": 2, "LIKE": 12, "NOT LIKE": 3, "!=": 1,
                 "OR": 2, "IS NULL": 1, "IS NOT NULL": 3}
HIGH_DISTINCT = 200          # > this many distinct values in the pool = high


# ---------------------------------------------------------------- helpers

def job_aliases(job_dir: str | Path = JOB_DIR) -> dict[str, str]:
    """{table: alias} using the alias JOB uses most often (digits removed)."""
    counts: dict[str, Counter] = {}
    for path in query_files(job_dir):
        for alias, table in parse_file(path).relations.items():
            counts.setdefault(table, Counter())[alias.rstrip("0123456789")] += 1
    return {t: c.most_common(1)[0][0] for t, c in counts.items()}


def lit(v) -> str:
    """SQL literal: numbers as they are, text quoted ('' escapes a quote)."""
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def like_pattern(rng: random.Random, value: str) -> str:
    """A LIKE pattern from a real value: one of its words, e.g. '%Downey%'."""
    words = re.findall(r"[A-Za-z0-9]{3,}", value)
    if not words:
        return "%" + value[:3].replace("%", "").replace("_", "") + "%"
    w = rng.choice(words)
    return rng.choice([f"%{w}%", f"%{w}%", f"{w}%"])


# ---------------------------------------------------------------- generator

class Generator:
    def __init__(self, graph: dict, pools: dict, aliases: dict[str, str],
                 seed: int = 0, max_filters: int = 2, max_high_filters: int = 1):
        self.graph = graph
        self.pools = pools
        self.aliases = aliases
        self.rng = random.Random(seed)
        self.max_filters = max_filters
        self.max_high_filters = max_high_filters
        self.high = {(t, c) for t, cols in pools.items() for c, info in cols.items()
                     if info["type"] == "text" and len(set(info["values"])) > HIGH_DISTINCT}

    def pick_tables(self, n: int) -> tuple[list[str], list[dict]]:
        """Random walk: returns (tables, join edges). Stops early if stuck."""
        rng = self.rng
        tables = [rng.choice(self.graph["tables"])]
        joins: list[dict] = []
        while len(tables) < n:
            frontier = [e for e in self.graph["edges"]
                        if (e["table_a"] in tables) != (e["table_b"] in tables)]
            if not frontier:
                break
            e = rng.choice(frontier)
            joins.append(e)
            tables.append(e["table_b"] if e["table_a"] in tables else e["table_a"])
        return tables, joins

    def make_filter(self, alias: str, col: str, info: dict, high: bool = False) -> str:
        rng, vals = self.rng, info["values"]
        ops = HIGH_TEXT_OPS if high else TEXT_OPS if info["type"] == "text" else INT_OPS
        op = rng.choices(list(ops), weights=list(ops.values()))[0]
        c = f"{alias}.{col}"
        if op in ("IS NULL", "IS NOT NULL"):
            return f"{c} {op}"
        if op == "IN":
            k = rng.randint(2, 5)
            items = sorted({lit(v) for v in rng.sample(vals, min(k, len(vals)))})
            return f"{c} IN ({', '.join(items)})"
        if op == "BETWEEN":
            lo, hi = sorted(rng.sample(vals, 2)) if len(vals) > 1 else (vals[0], vals[0])
            return f"{c} BETWEEN {lit(lo)} AND {lit(hi)}"
        if op in ("LIKE", "NOT LIKE"):
            return f"{c} {op} {lit(like_pattern(rng, rng.choice(vals)))}"
        if op == "OR":
            a = f"{c} = {lit(rng.choice(vals))}"
            b = f"{c} LIKE {lit(like_pattern(rng, rng.choice(vals)))}"
            return f"({a} OR {b})"
        return f"{c} {op} {lit(rng.choice(vals))}"         # =, !=, <, >

    def make_filters(self, table: str, high_left: list[int]) -> list[str]:
        """Filters for one table. high_left[0] = high-cardinality filters still allowed."""
        cols = self.pools.get(table, {})
        if not cols:
            return []
        k = self.rng.randint(0, min(self.max_filters, len(cols)))
        out = []
        for col in sorted(self.rng.sample(sorted(cols), k)):
            high = (table, col) in self.high
            if high:
                if high_left[0] == 0:
                    continue
                high_left[0] -= 1
            out.append(self.make_filter(self.aliases[table], col, cols[col], high))
        return out

    def query(self, min_tables: int, max_tables: int) -> str:
        tables, joins = self.pick_tables(self.rng.randint(min_tables, max_tables))
        a = self.aliases
        froms = ", ".join(f"{t} AS {a[t]}" for t in tables)
        high_left = [self.max_high_filters]
        preds = [p for t in tables for p in self.make_filters(t, high_left)]
        preds += [f"{a[e['table_a']]}.{e['col_a']} = {a[e['table_b']]}.{e['col_b']}"
                  for e in joins]
        where = f" WHERE {' AND '.join(preds)}" if preds else ""
        return f"SELECT COUNT(*) FROM {froms}{where};"

    def generate(self, n: int, min_tables: int = 1, max_tables: int = 10,
                 max_tries_factor: int = 10) -> list[str]:
        """n distinct queries (fewer only if duplicates keep coming)."""
        seen: dict[str, None] = {}
        for _ in range(n * max_tries_factor):
            if len(seen) == n:
                break
            seen.setdefault(self.query(min_tables, max_tables))
        return list(seen)


def load_generator(seed: int = 0, max_filters: int = 2, max_high_filters: int = 1,
                   pools_path: Path = DATA_DIR / "value_pools.json") -> Generator:
    pools = json.loads(Path(pools_path).read_text())
    return Generator(build_join_graph(JOB_DIR), pools, job_aliases(JOB_DIR),
                     seed=seed, max_filters=max_filters, max_high_filters=max_high_filters)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--min-tables", type=int, default=1)
    ap.add_argument("--max-tables", type=int, default=10)
    ap.add_argument("--max-filters", type=int, default=2, help="per table")
    ap.add_argument("--max-high-filters", type=int, default=1,
                    help="per query, on high-cardinality text columns")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    gen = load_generator(args.seed, args.max_filters, args.max_high_filters)
    queries = gen.generate(args.n, args.min_tables, args.max_tables)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for i, sql in enumerate(queries):
            f.write(json.dumps({"id": f"s{i:06d}", "sql": sql}, ensure_ascii=False) + "\n")
    print(f"{len(queries)} queries saved to {out}")
