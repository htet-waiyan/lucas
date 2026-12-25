# Build note: PostgreSQL's own plan (baseline step 7)

_Written 18 Dec 2026. The 1a example below was checked on the database on 18 Dec 2026 (PostgreSQL 18.6, default settings, parallel workers off)._

## What you are building

DP and A* each give a **plan tuple**, such as `(("ct", "mc"), "t")`. PostgreSQL also picks a plan, but it gives it as **EXPLAIN JSON**. Step 7 reads PostgreSQL's plan and converts it into the same tuple format. Then `c_out()` can score all methods in the same way.

```
DP          → plan tuple ───────────────────────┐
A*          → plan tuple ───────────────────────┼→ c_out(plan, cards) → results table (step 9)
PostgreSQL  → EXPLAIN JSON → to_plan() → plan tuple ┘
```

You are **not** searching for a plan here. PostgreSQL already did the search. You only read its answer.

One new file, `src/search/pg_plan.py`, with two jobs:

| Part | Needs the database? | Input | Output |
|---|---|---|---|
| A. Collect | yes | `join_order_benchmark/<query>.sql` | `baseline/pg_plans/<query>.json` (raw EXPLAIN output) |
| B. Convert and score | no | `baseline/pg_plans/<query>.json` + `baseline/cards/<query>.json` | `baseline/pg_plan_pg_est.txt` (results) |

**Why two parts?** Part A asks the database once and saves the raw answer. Part B only reads files. If Part B has a bug, you fix it and run it again without touching the database. The saved JSON is also a record of what PostgreSQL chose on that day (its choice can change after `ANALYZE` or a settings change).

## Part A: collect the plans

### A1. Use the original JOB query

Run EXPLAIN on `join_order_benchmark/<query>.sql`, **not** on the files in `explain/`.

- The `explain/` files use `SELECT *`. That was right for step 3, where you needed the row count of the joins.
- Here you want the plan PostgreSQL picks for the **real** query, which uses `SELECT MIN(...)`. The two usually get the same join order, but not always: the row width changes PostgreSQL's costs.

### A2. Fix the settings

Run this in the same session before each EXPLAIN:

```sql
SET max_parallel_workers_per_gather = 0;
```

This turns off parallel plans, so the plan is simpler and stable. Leave every other setting at its default. Current defaults (checked 18 Dec 2026):

| Setting | Value | What it means |
|---|---|---|
| `geqo` | on | Use the genetic optimiser for big queries |
| `geqo_threshold` | 12 | "Big" means 12 or more tables |
| `join_collapse_limit` | 8 | Only for explicit `JOIN ... ON` syntax. JOB uses a comma `FROM` list, so it does not apply |
| `from_collapse_limit` | 8 | Only for merging sub-queries into the `FROM` list. JOB has none |

### A3. Run EXPLAIN and save the whole output

```sql
EXPLAIN (FORMAT JSON) <contents of 1a.sql>
```

Save the result **as it is** to `baseline/pg_plans/1a.json`. Do not pick out parts yet.

To try 1a by hand (from `aiml589_project/`):

```sh
mkdir -p baseline/pg_plans
{ echo "SET max_parallel_workers_per_gather = 0;"
  echo "EXPLAIN (FORMAT JSON)"
  cat join_order_benchmark/1a.sql
} | psql -d imdb -qAt > baseline/pg_plans/1a.json
```

### A4. Code sketch for all 113 queries

Same style as `src/cardinality/collect_estimates.py`:

```python
import json, os
from pathlib import Path
import psycopg
from src.search.dp import job_queries

ROOT = Path(__file__).resolve().parents[1]
JOB_DIR = ROOT / "join_order_benchmark"
PLANS_DIR = ROOT / "baseline" / "pg_plans"

def collect(conn, query):
    sql = (JOB_DIR / f"{query}.sql").read_text()
    conn.execute("SET max_parallel_workers_per_gather = 0")
    result = conn.execute("EXPLAIN (FORMAT JSON) " + sql).fetchone()[0]
    PLANS_DIR.mkdir(parents=True, exist_ok=True)
    (PLANS_DIR / f"{query}.json").write_text(json.dumps(result, indent=1) + "\n")
```

Notes:

- psycopg turns the JSON column into a Python list for you, so `result` is already a list.
- Strip the trailing `;` from the SQL if psycopg complains. `EXPLAIN` takes one statement.
- 113 EXPLAINs take only seconds. EXPLAIN plans the query but does not run it.

## Part B: convert and score

### B1. Load the file

```python
node = json.loads(path.read_text())[0]["Plan"]
```

`[0]` because EXPLAIN returns a list with one item. `["Plan"]` is the top node of the tree.

### B2. Understand the tree

Every node has a `"Node Type"`. Some have `"Plans"` (their children). Scan nodes have an `"Alias"`. There are three kinds of node:

| Kind | How to spot it | Examples | What to do |
|---|---|---|---|
| **Table** | has `"Alias"` | `Seq Scan`, `Index Scan`, `Index Only Scan`, `Bitmap Heap Scan` | Return the alias. **Stop**: do not look at its children |
| **Join** | 2 children | `Nested Loop`, `Hash Join`, `Merge Join` | Return a pair `(left, right)` |
| **Wrapper** | 1 child, no alias | `Aggregate`, `Hash`, `Sort`, `Materialize`, `Memoize` | Skip it: return the plan of its child |

**Why stop at a table node?** A `Bitmap Heap Scan` has a child, a `Bitmap Index Scan`, which has no alias. It is part of how PostgreSQL reads that one table, not another table. If you kept going down, you would reach a node with 0 children and no alias.

### B3. Worked example: query 1a

The real tree from EXPLAIN (shortened: node type, alias and `Plan Rows` only):

```
Aggregate                                  rows=1        ← wrapper
  Nested Loop                              rows=110      ← join
    Hash Join                              rows=110      ← join
      Nested Loop                          rows=441      ← join
        Nested Loop                        rows=12213    ← join
          Seq Scan [it]                    rows=1        ← table
          Bitmap Heap Scan [mi_idx]        rows=345009   ← table (stop here)
            Bitmap Index Scan              rows=345009      (never visited)
        Index Scan [mc]                    rows=1        ← table
      Hash                                 rows=1        ← wrapper
        Seq Scan [ct]                      rows=1        ← table
    Index Scan [t]                         rows=1        ← table
```

Convert from the bottom up:

1. `Nested Loop (it, mi_idx)` → `("it", "mi_idx")`
2. `Nested Loop (..., mc)` → `(("it", "mi_idx"), "mc")`
3. `Hash` is a wrapper → `"ct"`
4. `Hash Join (..., ct)` → `((("it", "mi_idx"), "mc"), "ct")`
5. `Nested Loop (..., t)` → `(((("it", "mi_idx"), "mc"), "ct"), "t")`
6. `Aggregate` is a wrapper → same tuple

Result: `(((it ⋈ mi_idx) ⋈ mc) ⋈ ct) ⋈ t`, a left-deep plan. With `pg_est` cards, **C_out = 12,874**. That is the same cost as DP's optimal plan (`(ct ⋈ ((it ⋈ mi_idx) ⋈ mc)) ⋈ t`). The two trees look different, but they build the same intermediate sets (it-mi_idx, it-mc-mi_idx, ct-it-mc-mi_idx), so C_out is the same. Expect bigger differences on larger queries.

**Do not use the `rows=` numbers in this tree.** Look at `Index Scan [mc] rows=1`. On the inner side of a Nested Loop, `Plan Rows` is the estimate **per loop** (per row from the outer side), not the total. Always score with `cards/`, which has one clear number per sub-query.

### B4. Code sketch for the converter

```python
def to_plan(node):
    """EXPLAIN JSON node → plan tuple (same format as DP and A*)."""
    if "Alias" in node:                      # table: stop here
        return node["Alias"]
    children = node.get("Plans", [])
    if len(children) == 2:                   # join
        return (to_plan(children[0]), to_plan(children[1]))
    if len(children) == 1:                   # wrapper
        return to_plan(children[0])
    raise ValueError(f"unexpected node: {node['Node Type']}")
```

Notes:

- **The error at the end is important.** If a node type you did not expect appears, you want the code to stop and tell you, not to return a wrong plan quietly.
- **Left/right order.** PostgreSQL lists the outer side first, then the inner side. C_out does not care about the order, so `(A, B)` and `(B, A)` cost the same.
- A real JOB plan should not contain sub-plans (`InitPlan`, `SubPlan`). If one appears, the error above will catch it.

### B5. Check the plan

For every query:

1. **All tables, once each.** `tables(plan)` (from `src/core/cost.py`) must equal the set of aliases in the query graph. Also count the leaves: the count must equal the number of tables, so no table appears twice.
2. **Cross products.** `c_out(plan, cards)` raises a `KeyError` if the plan joins two pieces that no join predicate links. PostgreSQL's plans can do this. See "What we found when we ran it" below.

### B6. Score the plan

```python
cost_est  = c_out(plan, load_cards(q, "pg_est"))   # now
cost_true = c_out(plan, load_cards(q, "true"))     # after step 8
```

`cost_true` is the number that counts in the results table (step 9). `cost_est` is mostly for the sanity check below.

### B7. Sanity check against DP

With `pg_est` cards, PostgreSQL's C_out must be **greater than or equal to** DP's C_out (`baseline/dp_pg_est.txt`).

- DP finds the minimum C_out over all plans, so nothing can be lower.
- If PostgreSQL's C_out is **lower**, there is a bug in your converter (or in DP).
- If it is **higher**, that is normal. PostgreSQL minimises its own cost model (disk reads, CPU, memory), not C_out. Its "best" plan is not always the C_out best plan.

### B8. Record extra facts

For each query, also record:

| Column | Why |
|---|---|
| number of tables | 12 or more means PostgreSQL used **GEQO** |
| `geqo` (yes/no) | GEQO is PostgreSQL's built-in **genetic algorithm**. It does not search every plan, so it can miss the best one. Useful for the GA/GP discussion with Dr Ma |
| left-deep or bushy | A plan is left-deep if every join has a table (a string) as its right child. DP and A* can return bushy plans. PostgreSQL usually returns left-deep plans |
| PostgreSQL `"Total Cost"` of the top node | Optional. PostgreSQL's own cost, in its own units. Useful later |

GEQO queries in JOB (20 of 113, checked 18 Dec 2026):

- 12 tables: 24a/b, 26a/b/c, 27a/b/c, 30a/b/c
- 14 tables: 28a/b/c, 33a/b/c
- 17 tables: 29a/b/c

GEQO uses random numbers, but `geqo_seed` is 0 by default, so it gives the same plan each time (unless the statistics change).

### B9. Write the results file

`baseline/pg_plan_pg_est.txt`, in the same style as `dp_pg_est.txt`:

```
query tables geqo  left-deep          C_out  plan
   1a      5   no        yes         12,874  (((it ⋈ mi_idx) ⋈ mc) ⋈ ct) ⋈ t
```

Use `show(plan)` from `src/core/cost.py` for the plan column. Print `...` for queries with more than 8 tables, as DP does. After step 8, make `pg_plan_true.txt` with a `--source true` flag, like `dp.py`.

## Tests (put in `tests/test_pg_plan.py`)

Use small hand-made JSON trees, so the tests do not need the database.

1. **Two tables:** `Hash Join` with `Seq Scan [a]` and `Hash` → `Seq Scan [b]` gives `("a", "b")`. Checks joins and that wrappers are skipped.
2. **Bitmap scan:** a `Bitmap Heap Scan [a]` with a `Bitmap Index Scan` child gives `"a"`. Checks that you stop at the alias.
3. **Top wrapper:** an `Aggregate` on top of a join gives the same tuple as the join alone.
4. **Unknown node:** a node with no alias and no children raises `ValueError`.
5. **Real 1a file:** `to_plan` on `baseline/pg_plans/1a.json` gives `(((("it", "mi_idx"), "mc"), "ct"), "t")`, and `c_out` with `pg_est` is 12,874. (Skip this test if the file does not exist.)
6. **All 113 queries:** each plan has every table once, and `c_out(plan, pg_est) >= DP's C_out`.

## Order of work

1. Run A3 by hand on 1a. Open the JSON. Draw the tree on paper and write the tuple you expect.
2. Write `to_plan` and tests 1 to 5. Check that the 1a result matches your paper version.
3. Write Part A for all queries and run it. It takes a few seconds.
4. Run Part B on all queries. Check B5 and B7 on every query.
5. Update the baseline README: mark step 7 done, and add a log line with the date, the settings, how many queries used GEQO, and how many PostgreSQL plans had a higher C_out than DP.

Step 7 does not need the true counts. You can do it while step 8 runs overnight, and add the `true` scores afterwards.

## What we found when we ran it (18 Dec 2026)

The first run scored 109 of 113 queries. The other 4 had joins with no row count in `cards/`. There were two reasons, and neither was a converter bug.

**1. Implied join predicates (32a, 32b).** 32a has `t1.id = mk.movie_id` and `ml.movie_id = t1.id`. Both use `t1.id`, so `mk.movie_id = ml.movie_id` must also be true. PostgreSQL puts the columns linked by `=` into one group (an **equivalence class**) and can join any two tables in the group. It joined `mk` and `ml` directly. Our query graph only had the written predicates, so DP and A* could not use that join.

- A new edge is implied only through **the same column**. `ct.id = mc.company_type_id` and `t.id = mc.movie_id` use different columns of `mc`, so there is no `ct ── t` edge.
- Fix: `QueryGraph.add_implied_joins()` (step 2). It adds 1 implied join in each of 5 queries (29a/b/c, 32a/b) and 22 new sub-queries. The old sub-query SQL did not change.
- Effect: DP and A* now find a better plan for 32a and 32b (C_out 101 → 78), the same plan PostgreSQL found.
- For the report: "The query graph includes implied join predicates (the transitive closure of the equality predicates), as PostgreSQL does."

**2. Real cross products (33a, 33b).** These are GEQO queries. GEQO joined 1-row tables (`it2`, `kt2`) with no join predicate. For a 1-row table this is cheap, so PostgreSQL allows it.

- A cross product of A and B has exactly |A| × |B| rows. So the size of a disconnected set is the product of the sizes of its connected parts. This is exact for true counts.
- Fix: `c_out(plan, card, graph=g)` (step 4). It uses this rule when a set is not in `cards/`. Without `graph`, `c_out` still raises KeyError, so DP and A* are checked as before.
- `cross_products(plan, g)` counts these joins: 33a has 2, 33b has 1, and all other plans have 0.

**Results with PostgreSQL estimates** (`baseline/pg_plan_pg_est.txt`):

| | Value |
|---|---|
| Queries scored | 113 of 113 |
| Same C_out as DP | 38 |
| Median PostgreSQL / DP ratio | 1.23 |
| Worst | 23a (about 19,500x), 23c (3,500x), 18a and 7a (about 1,600x), 7b (530x) |
| GEQO queries (20) | median 3.2x, only 1 equal to DP |
| Left-deep plans | 60 of 113 |

Remember these use PostgreSQL's estimates for both search and scoring. The real comparison comes after step 8, when plans are scored with true counts.
