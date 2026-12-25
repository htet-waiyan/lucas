# Build note: results table (baseline step 9)

_Written 20 Dec 2026. Answers RQ1: how much do PostgreSQL's cardinality estimation errors hurt the join orders that DP and A\* find on JOB?_

## What you are building

Step 9 does not search for anything new except the oracle plans. It collects the plans you already have, scores them all **in the same way** with the true counts, and summarises them.

```
              search with         →  plan  →  score with true counts  →  ÷ oracle  →  plan quality
DP / A*       PostgreSQL estimates
DP / A*       true counts (oracle)
PostgreSQL    its own estimates + cost model
```

Two new files:

| File | Job | Needs the database? |
|---|---|---|
| `src/search/run_search.py` | Run DP or A* with one cardinality source and **save every plan** to `baseline/results/<method>_<source>.json` | No |
| `src/results.py` | Read all saved plans, score them with true counts, write the per-query table and the summary | No |

**Why save plans first?** The current `.txt` files are for reading only: they show `...` instead of the plan for 51 queries with more than 8 tables, and they only have the cost under PostgreSQL's estimates. Saving plans as data keeps **searching** and **scoring** apart, the same way `pg_plans/` works for step 7. If you change the scoring later, you do not need to search again.

## Key ideas first

**1. Search with one source, score with the true counts.** Every plan is scored with `c_out(plan, true)`, whatever numbers were used to pick it. The estimates only decide *which* plan is chosen. Reality decides what it costs.

**2. Plan quality.**

```
quality(plan) = C_out(plan, true) / C_out(oracle plan, true)
```

1 means as good as the best plan. 2.5 means 2.5 times more work. The **oracle plan** is DP with the true counts: the best plan C_out can find for that query.

**3. Real example, query 6a** (checked 20 Dec 2026):

| | Plan | C_out (true) | Quality |
|---|---|---|---|
| DP with estimates | `(ci ⋈ ((k ⋈ mk) ⋈ t)) ⋈ n` | 1,255 | 2.45 |
| DP with true counts (oracle) | `((ci ⋈ n) ⋈ (k ⋈ mk)) ⋈ t` | 512 | 1.00 |

In 1a, both pick the same plan, so quality is 1, even though the estimate of its cost was far off (12,874 estimated vs 681 true). **Wrong estimates only matter when they change which plan is picked.** That is the key point of RQ1.

**4. Queries used.** 111 queries. 29a and 29c are left out because 10 of their sub-queries have no true count (decision of 20 Dec 2026). Do not hard-code these two: skip any query whose `cards/` file has a `true` value of `null`, and print which ones were skipped.

## Part A: save the plans (`src/search/run_search.py`)

### A1. Plans as JSON

JSON has no tuples, so store a plan as nested lists, and turn it back into tuples when you read it:

```python
def plan_to_json(plan):            # ("a", ("b", "c")) -> ["a", ["b", "c"]]
    return plan if isinstance(plan, str) else [plan_to_json(plan[0]), plan_to_json(plan[1])]

def plan_from_json(x):             # ["a", ["b", "c"]] -> ("a", ("b", "c"))
    return x if isinstance(x, str) else (plan_from_json(x[0]), plan_from_json(x[1]))
```

### A2. The runs

| Output file | Method | Source | Queries |
|---|---|---|---|
| `results/dp_pg_est.json` | DP | `pg_est` | 113 |
| `results/astar_pg_est.json` | A* | `pg_est` | 113 |
| `results/dp_true.json` | DP | `true` | 111 (the oracle) |
| `results/astar_true.json` | A* | `true` | 111 |

PostgreSQL's plans are already saved in `pg_plans/`. No new run is needed.

### A3. What to store per query

```json
{"6a": {"plan": [["ci", [["k", "mk"], "t"]], "n"],
        "c_out_search": 235,
        "seconds": 0.0004,
        "tables": 5}}
```

- `c_out_search`: the cost under the numbers used for the search. It is what the method *thought* the plan would cost.
- For A*, also store `expanded` and `created` (search effort).
- At the top of the file, store a small header: date, method, source, and the git commit if you have one. It makes the file traceable.

Usage:

```sh
python -m src.search.run_search dp --source pg_est
python -m src.search.run_search astar --source true
```

DP takes about 35 s for all queries, A* about 2 s.

## Part B: score and summarise (`src/results.py`)

### B1. Score every plan with true counts

For each query and each method:

```python
true = load_cards(q, "true")
g = parse_file(JOB_DIR / f"{q}.sql")
cost = c_out(plan, true, graph=g)     # graph=g: PostgreSQL plans may have cross products
quality = cost / oracle_cost
```

Five methods per query:

| Method label | Plans from |
|---|---|
| PostgreSQL | `pg_plans/` (step 7, `to_plan`) |
| DP + PG estimates | `results/dp_pg_est.json` |
| A* + PG estimates | `results/astar_pg_est.json` |
| DP + true (oracle) | `results/dp_true.json` |
| A* + true | `results/astar_true.json` |

### B2. Per-query table

Write `results/plan_quality.csv`, one row per query:

```
query,tables,geqo,c_out_oracle,q_postgres,q_dp_est,q_astar_est,q_astar_true
6a,5,no,512,...,2.45,2.45,1.00
```

A CSV is easy to open in a spreadsheet or load with pandas for charts.

### B3. Summary table

For each method, over the 111 queries:

| Statistic | Why |
|---|---|
| **Geometric mean** of quality | Ratios range from 1 to thousands. The normal mean would be ruled by one or two huge values. The geometric mean (the mean of the logs, turned back) treats "2 times worse" and "half" fairly |
| **Median** | The typical query |
| **90th percentile** and **max** | The bad cases. A good optimiser must avoid disasters, not only be good on average (your robustness metric) |
| **Optimal**: how many queries have quality = 1 | Easy to understand |
| **Within 2x**: how many have quality ≤ 2 | Another easy count |
| **Total search time** | DP vs A* |

Show it **twice**: for all 111 queries, and split into small (under 12 tables) and large (12 or more, where PostgreSQL uses GEQO).

Write it to `results/summary.md` as a Markdown table, so you can paste it into an email or the report.

### B4. Optional: how wrong were the estimates?

A small extra table: the **q-error** of PostgreSQL's estimates over all sub-queries.

```
q-error = max(est / true, true / est)      (1 = perfect; use max(x, 1) for both to avoid 0)
```

Report the median, 90th percentile and max, also split by sub-query size (number of tables). It shows that errors grow with the number of joins, as Leis et al. (2015) found. It will also be the baseline for your learned estimator later.

## Checks (in tests and in the script)

1. **The oracle is 1.** `quality(DP + true) == 1` on every query, by definition.
2. **A* matches the oracle.** `C_out(A* + true) == C_out(DP + true)` on every query. The plans may differ when two plans tie, but the cost must be the same.
3. **DP and A* with estimates are at least 1.** No plan can beat the oracle.
4. **PostgreSQL can be below 1, only with cross products.** DP and A* never use cross products. PostgreSQL's GEQO plans for 33a and 33b do, and a cross product with a 1-row table can be cheap. So PostgreSQL's quality could be just under 1 on those two. If it happens, it is correct: report it and say why. Below 1 on any other query is a bug.
5. **Division by zero.** If a query's true result is empty, its C_out could be 0. Check whether any oracle C_out is 0. If so, report those queries separately instead of dividing.
6. **Ties.** DP and A* with estimates have the same estimated cost, but if they choose different plans of equal cost, their true costs can differ. That is why both get their own row. Count how often it happens.

## Tests (put in `tests/test_results.py`)

1. `plan_from_json(plan_to_json(p)) == p` for a table, a left-deep plan and a bushy plan.
2. For 6a: DP with estimates has quality about 2.45 and DP with true has quality 1.
3. A query with a `null` true count (29a) is skipped, not crashed on.
4. Checks 1 to 3 above on all 111 queries (read from the saved results files).

## Order of work

1. Write `plan_to_json` / `plan_from_json` and test 1.
2. Write `run_search.py` and run all 4 runs. Check that `dp_pg_est.json` gives the same C_out as `dp_pg_est.txt`.
3. Write the scoring (B1) and the CSV (B2). Look at 6a and 1a by hand.
4. Write the summary (B3). Run the checks.
5. Optional: the q-error table (B4).
6. Look at the 5 worst queries for each method. For each one, find the sub-query whose estimate was most wrong. This is the story you tell Dr Ma.
7. Update the baseline README and progress.md.

## What to send Dr Ma

A short email or a one-page note with:

- the summary table (all queries, and small vs large)
- 2 or 3 sentences on what it shows (for example: "With PostgreSQL's estimates, DP finds the optimal plan for X of 111 queries; the median plan is Y times worse than the oracle, and the worst is Z times worse.")
- one example query (like 6a) to make it concrete
- what comes next: the learned estimator, whose goal is to close this gap

This is the baseline she asked for on 2 Dec 2026.
