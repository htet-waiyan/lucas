"""Score all plans with true counts and summarise (baseline step 9, part B).

Build note: baseline/build_notes/step9_results.md

    quality(plan) = C_out(plan, true) / C_out(oracle plan, true)

The oracle plan is DP with true counts. Every plan is scored with the true
counts, whatever numbers were used to pick it.

Reads   baseline/results/{dp,astar}_{pg_est,true}.json   (python -m src.search.run_search)
        baseline/pg_plans/<query>.json                   (python -m src.search.pg_plan collect)
Writes  baseline/results/plan_quality.csv   one row per query
        baseline/results/summary.md         summary tables

Usage:
    python -m src.results
"""

from __future__ import annotations

import csv
import math
import statistics
import time
from dataclasses import dataclass

from src.core.cost import c_out, load_cards
from src.search.dp import JOB_DIR, job_queries
from src.search.pg_plan import load_plan_json, to_plan
from src.core.query_graph import parse_file
from src.search.run_search import RESULTS_DIR, load_results

GEQO_THRESHOLD = 12

# (column name, label, where the plans come from)
METHODS = [
    ("postgres", "PostgreSQL optimiser", "pg_plans"),
    ("dp_est", "DP + PG estimates", ("dp", "pg_est")),
    ("astar_est", "A* + PG estimates", ("astar", "pg_est")),
    ("dp_true", "DP + true (oracle)", ("dp", "true")),
    ("astar_true", "A* + true", ("astar", "true")),
]


@dataclass
class Row:
    query: str
    tables: int
    oracle: float                   # C_out of the oracle plan, true counts
    cost: dict[str, float]          # method -> C_out(plan, true)
    quality: dict[str, float]       # method -> cost / oracle
    seconds: dict[str, float]       # method -> search time (DP and A* only)

    @property
    def geqo(self) -> bool:
        return self.tables >= GEQO_THRESHOLD


def true_queries() -> tuple[list[str], list[str]]:
    """(queries with every true count, queries skipped)."""
    ok, skipped = [], []
    for q in job_queries():
        try:
            load_cards(q, "true")
            ok.append(q)
        except ValueError:
            skipped.append(q)
    return ok, skipped


def score_all() -> tuple[list[Row], list[str], list[Row]]:
    """(rows with a quality, queries skipped, rows whose oracle C_out is 0).

    If the oracle C_out is 0 (the best plan hits an empty result at once,
    e.g. 5a, 5b), the ratio cannot be computed. Those rows are returned
    separately, with quality left empty, and reported by their C_out.
    """
    queries, skipped = true_queries()
    zero = []
    saved = {name: load_results(*src) for name, _, src in METHODS if src != "pg_plans"}
    rows = []
    for q in queries:
        g = parse_file(JOB_DIR / f"{q}.sql")
        true = load_cards(q, "true")
        plans = {name: (to_plan(load_plan_json(q)) if src == "pg_plans" else saved[name][q]["plan"])
                 for name, _, src in METHODS}
        cost = {name: c_out(p, true, graph=g) for name, p in plans.items()}
        oracle = cost["dp_true"]
        seconds = {name: saved[name][q]["seconds"] for name in saved}
        if oracle == 0:
            zero.append(Row(q, len(g.relations), 0, cost, {}, seconds))
            continue
        rows.append(Row(q, len(g.relations), oracle, cost,
                        {name: c / oracle for name, c in cost.items()}, seconds))
    return rows, skipped, zero


def check(rows: list[Row]) -> list[str]:
    """The checks from the build note. Returns a list of problems (empty = fine)."""
    problems = []
    for r in rows:
        if r.quality["dp_true"] != 1:
            problems.append(f"{r.query}: oracle quality is not 1")
        if not math.isclose(r.cost["astar_true"], r.oracle, rel_tol=1e-9):
            problems.append(f"{r.query}: A* + true does not match the oracle")
        for name in ("dp_est", "astar_est"):
            if r.quality[name] < 1 - 1e-9:
                problems.append(f"{r.query}: {name} beats the oracle")
        if r.quality["postgres"] < 1 - 1e-9 and r.query not in ("33a", "33b"):
            problems.append(f"{r.query}: PostgreSQL beats the oracle without cross products")
    return problems


# ---------------------------------------------------------------- summary

def geo_mean(xs: list[float]) -> float:
    return math.exp(sum(math.log(x) for x in xs) / len(xs))


def percentile(xs: list[float], p: float) -> float:
    """Linear interpolation, like numpy's default."""
    xs = sorted(xs)
    i = (len(xs) - 1) * p
    lo, hi = math.floor(i), math.ceil(i)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def fmt(x: float) -> str:
    if x >= 1000:
        return f"{x:,.0f}"
    return f"{x:.2f}"


def summary_table(rows: list[Row]) -> str:
    n = len(rows)
    lines = ["| Method | Geo. mean | Median | 90th pct | Max | Optimal | Within 2x | Search time |",
             "|---|---|---|---|---|---|---|---|"]
    for name, label, _ in METHODS:
        q = [r.quality[name] for r in rows]
        optimal = sum(math.isclose(x, 1, rel_tol=1e-9) for x in q)
        within2 = sum(x <= 2 + 1e-9 for x in q)
        secs = [r.seconds[name] for r in rows if name in r.seconds]
        time_s = f"{sum(secs):.1f} s" if secs else "–"
        lines.append(f"| {label} | {fmt(geo_mean(q))} | {fmt(statistics.median(q))} | "
                     f"{fmt(percentile(q, 0.9))} | {fmt(max(q))} | {optimal} of {n} | "
                     f"{within2} of {n} | {time_s} |")
    return "\n".join(lines)


def worst_table(rows: list[Row], name: str, k: int = 5) -> str:
    worst = sorted(rows, key=lambda r: -r.quality[name])[:k]
    lines = ["| Query | Tables | Quality | C_out (plan) | C_out (oracle) |", "|---|---|---|---|---|"]
    for r in worst:
        lines.append(f"| {r.query} | {r.tables} | {fmt(r.quality[name])} | "
                     f"{r.cost[name]:,.0f} | {r.oracle:,.0f} |")
    return "\n".join(lines)


def qerror_table(queries: list[str]) -> str:
    """q-error of PostgreSQL's estimates over all sub-queries, by sub-query size."""
    by_size: dict[int, list[float]] = {}
    for q in queries:
        est, true = load_cards(q, "pg_est"), load_cards(q, "true")
        for k in est:
            e, t = max(est[k], 1), max(true[k], 1)
            by_size.setdefault(k.count("-") + 1, []).append(max(e / t, t / e))
    groups = [("1", [1]), ("2", [2]), ("3", [3]), ("4", [4]), ("5 to 6", [5, 6]),
              ("7 to 9", [7, 8, 9]), ("10 or more", list(range(10, 18)))]
    lines = ["| Tables in sub-query | Sub-queries | Median | 90th pct | Max |", "|---|---|---|---|---|"]
    every = []
    for label, sizes in groups:
        xs = [x for s in sizes for x in by_size.get(s, [])]
        every += xs
        if xs:
            lines.append(f"| {label} | {len(xs):,} | {fmt(statistics.median(xs))} | "
                         f"{fmt(percentile(xs, 0.9))} | {fmt(max(xs))} |")
    lines.append(f"| **All** | {len(every):,} | {fmt(statistics.median(every))} | "
                 f"{fmt(percentile(every, 0.9))} | {fmt(max(every))} |")
    return "\n".join(lines)


def write_csv(rows: list[Row]) -> None:
    path = RESULTS_DIR / "plan_quality.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["query", "tables", "geqo", "c_out_oracle"]
                   + [f"c_out_{n}" for n, _, _ in METHODS] + [f"q_{n}" for n, _, _ in METHODS])
        for r in rows:
            w.writerow([r.query, r.tables, "yes" if r.geqo else "no", round(r.oracle)]
                       + [round(r.cost[n]) for n, _, _ in METHODS]
                       + [f"{r.quality[n]:.4f}" for n, _, _ in METHODS])


def zero_table(zero: list[Row]) -> str:
    lines = ["| Query | " + " | ".join(label for _, label, _ in METHODS) + " |",
             "|---|" + "---|" * len(METHODS)]
    for r in zero:
        lines.append(f"| {r.query} | " + " | ".join(f"{r.cost[n]:,.0f}" for n, _, _ in METHODS) + " |")
    return "\n".join(lines)


def share_one_row(queries: list[str]) -> tuple[int, int]:
    """How many join sub-queries PostgreSQL estimates at 1 row (its minimum)."""
    n = one = 0
    for q in queries:
        for k, v in load_cards(q, "pg_est").items():
            if "-" in k:
                n += 1
                one += v <= 1
    return one, n


def write_summary(rows: list[Row], skipped: list[str], problems: list[str],
                  zero: list[Row]) -> str:
    small = [r for r in rows if not r.geqo]
    large = [r for r in rows if r.geqo]
    ties = sum(r.cost["dp_est"] != r.cost["astar_est"] for r in rows)
    one, n_join = share_one_row([r.query for r in rows])
    text = f"""# Baseline results (step 9)

_Generated {time.strftime('%d %b %Y %H:%M')} by `python -m src.results`._

Plan quality = C_out of the plan with **true** counts ÷ C_out of the oracle plan (DP with true counts). 1 is best.
{len(rows)} JOB queries. Left out (missing true counts): {', '.join(skipped) or 'none'}.
Reported separately (oracle C_out is 0, so no ratio): {', '.join(r.query for r in zero) or 'none'}.

## All queries ({len(rows)})

{summary_table(rows)}

## Small queries: under {GEQO_THRESHOLD} tables ({len(small)})

{summary_table(small)}

## Large queries: {GEQO_THRESHOLD} or more tables, PostgreSQL uses GEQO ({len(large)})

{summary_table(large)}

## Worst queries

DP + PostgreSQL estimates:

{worst_table(rows, 'dp_est')}

PostgreSQL optimiser:

{worst_table(rows, 'postgres')}

## How wrong are PostgreSQL's estimates? (q-error over all sub-queries)

q-error = max(estimate / true, true / estimate), with both at least 1. 1 is perfect.

{qerror_table([r.query for r in rows])}

## Queries with an oracle C_out of 0

These queries return no rows on this data, and the best plan reaches an empty intermediate result at its first join, so every later step is empty too. The ratio is undefined. C_out with true counts:

{zero_table(zero)}

## Notes

- Search time is the time of the join order search only (DP or A*), with the cardinalities already loaded.
- **Ties.** DP and A* with estimates always find the same *estimated* cost, but their plans have different *true* costs on {ties} of {len(rows)} queries. They pick different plans among plans that tie under the estimates, and break ties differently. Main cause: PostgreSQL estimates {one:,} of {n_join:,} join sub-queries ({100 * one / n_join:.0f}%) at 1 row, its minimum, so many plans get the same estimated cost. The DP vs A* difference in plan quality is tie-breaking, not search quality.
- **Small oracle costs give extreme ratios.** 2c, 10b and 32a return no rows, so their oracle C_out is very small (2c: 4). Use the geometric mean and median for the overall picture.
- PostgreSQL's plans for 33a and 33b use cross products (GEQO). DP and A* never do.
- Checks: {'all passed' if not problems else '; '.join(problems)}.
"""
    (RESULTS_DIR / "summary.md").write_text(text)
    return text


if __name__ == "__main__":
    rows, skipped, zero = score_all()
    problems = check(rows)
    write_csv(rows)
    print(write_summary(rows, skipped, problems, zero))
