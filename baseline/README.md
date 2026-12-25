# Baseline: steps in order

_Created: 15 Dec 2026. Last updated: 18 Dec 2026._

**Goal:** a results table on JOB that compares join orders from PostgreSQL, DP and A*, using PostgreSQL's estimates and true cardinalities. This is the baseline Dr Ma asked for (2 Dec 2026), and it gives the first answer to RQ1.

Run all Python with the project's virtual environment: `.venv/bin/python`.

## Steps

| # | Step | Scope | Status |
|---|---|---|---|
| 1 | **Database setup** | PostgreSQL 18.6 + IMDb (May 2013 data) + 113 JOB queries. See [setup_job_imdb.md](../setup_job_imdb.md). | Done |
| 2 | **Query graph** | Parse each JOB query into tables (nodes), filters, and join predicates (edges). Code: [src/core/query_graph.py](../src/core/query_graph.py). | Done (all 113 queries parse, tests pass). 18 Dec 2026: implied joins added (see log) |
| 3 | **PostgreSQL estimates** | For every connected sub-query, run `EXPLAIN (FORMAT JSON) SELECT * ...` and read `Plan Rows` of the top node. Save to `cards/<query>.json` as `pg_est`. | Done (15 Dec 2026). 18 Dec 2026: 71,406 sub-queries (22 new from implied joins) |
| 4 | **C_out cost function** | Plan cost = sum of the row counts of all intermediate results. Takes a plan and a cardinality source. Build note: [build_notes/step4_c_out.md](build_notes/step4_c_out.md). Code: [src/core/cost.py](../src/core/cost.py). | Done (16 Dec 2026, 14 tests pass) |
| 5 | **DP** | Exact optimal plan for the given cardinalities. The reference: A* must give the same cost. Build note: [build_notes/step5_dp.md](build_notes/step5_dp.md). Code: [src/search/dp.py](../src/search/dp.py). | Done (17 Dec 2026) with PostgreSQL estimates |
| 6 | **A\*↑ + h_zero** | Bottom-up A*, as in Haffner and Dittrich (2023) §2.2 and §3. Check that its cost equals DP's on every query. Code: [src/search/astar.py](../src/search/astar.py). | Done (18 Dec 2026) with PostgreSQL estimates; matches DP on all 113 |
| 7 | **PostgreSQL's own plan** | Read PostgreSQL's chosen join order from `EXPLAIN` on the full query, and score it with C_out. Build note: [build_notes/step7_pg_plan.md](build_notes/step7_pg_plan.md). Code: [src/search/pg_plan.py](../src/search/pg_plan.py). | Done (18 Dec 2026) with PostgreSQL estimates: all 113 scored |
| 8 | **True cardinalities** | For every connected sub-query, run `SELECT COUNT(*) ...`. Save to `cards/<query>.json` as `true`. Slow: run overnight. Code: [src/cardinality/collect_counts.py](../src/cardinality/collect_counts.py), run with `scripts/collect_baseline.sh counts`. Resumable; time limit per sub-query in passes (60 s, 10 min, 60 min); reconnects if the connection is lost. | Done (20 Dec 2026): 71,396 of 71,406. 111 of 113 queries complete (29a, 29c left out) |
| 9 | **Results table** | For each method (PostgreSQL; DP and A* with PostgreSQL estimates; DP and A* with true cardinalities): plan quality = C_out with true counts ÷ oracle C_out, and search time. Send to Dr Ma. Build note: [build_notes/step9_results.md](build_notes/step9_results.md). Code: [src/search/run_search.py](../src/search/run_search.py), [src/results.py](../src/results.py). Output: [results/summary.md](results/summary.md), `results/plan_quality.csv`. | Done (20 Dec 2026) |
| 10 | **Real run time** (later) | Force plans in PostgreSQL with pg_hint_plan and time them. Not needed for the first baseline. | Later |
| 11 | **GA / GP baseline** (added 18 Dec 2026, Dr Ma's feedback) | Existing GA or GP join ordering method (past student's thesis or code). Plug into the same harness: same C_out cost and same cardinality sources (`cards/`). GA/GP are random, so run each query with several seeds (e.g. 10) and report mean and worst. Add rows to the step 9 table. | To do (ask Dr Ma for code first) |

## Key ideas

- **Learning note:** [build_notes/dp_and_astar_explained.md](build_notes/dp_and_astar_explained.md) explains DP and A* step by step, with real 1a numbers.

- **Connected sub-query:** a subset of the query's tables that the join predicates (written or implied) link together. Order does not matter. Each one gets its own SQL with only its tables, the joins between them, and their filters. Query 1a has 19 (5 single tables + 14 joined).
- **Two cardinality sources:** PostgreSQL estimates (`EXPLAIN`, fast) are what the search *uses*. True counts (`COUNT(*)`, slow) are what every plan is *scored* with, and they are also the training labels for the learned estimator.
- **Use `SELECT *` under EXPLAIN,** not the original `SELECT MIN(...)`. Otherwise the top plan node is an aggregate with 1 row.
- **Test on a few queries first** (1a, 2a, 3a), then run all 113.

## Folder layout

| Path | Contents |
|---|---|
| `explain/<query>/` | One `EXPLAIN` SQL file per connected sub-query, named `<size>_<aliases>.sql` |
| `pg_plans/<query>.json` | Raw `EXPLAIN (FORMAT JSON)` output of each original JOB query (step 7) |
| `results/` | Step 9: saved plans per run (`<method>_<source>.json`), `plan_quality.csv`, `summary.md` |
| `count_status/<query>.json` | Step 8: only the sub-queries that timed out, were too big (temp files over 2 GB) or failed. `{}` means all counted. The counts themselves are in `cards/` as `true` |
| `logs/` | Step 8 run logs |
| `cards/<query>.json` | Both cardinalities per sub-query: `{"mc-t": {"pg_est": 18564, "true": null}, ...}`. Code: [src/cardinality/collect_estimates.py](../src/cardinality/collect_estimates.py) |

Write the SQL files with:

```sh
.venv/bin/python -m src.cardinality.write_subqueries data/join_order_benchmark/1a.sql
```

## Log

- **18 Dec 2026:** Dr Ma asked to compare with existing GA or GP methods. Steps 1 to 10 stay the same; step 11 added.

- **15 Dec 2026:** steps 1 and 2 done. `EXPLAIN` files written for 1a (19 sub-queries) and checked on the database. Estimate for the full 1a query: 110 rows.
- **15 Dec 2026:** step 3 done. `EXPLAIN` files for all 113 queries (71,384 sub-queries, 279 MB) and PostgreSQL estimates saved in `cards/` (4.8 MB). Took about 8 minutes; the 29a/b/c queries (13,246 sub-queries each) took about 2.5 minutes each. `explain/` can be regenerated, so keep it out of Git.
- **16 Dec 2026:** step 4 done. `src/core/cost.py` has `c_out()` (Def. 2) and `edge_weight()` (Def. 4). Tested on 1a: plan A = 17,308, plan B = 12,874, bushy plan C = 29,177.
- **17 Dec 2026:** step 5 done. `src/search/dp.py` runs on all 113 queries with PostgreSQL estimates in 33 s (29a/b/c about 10 s each). Matches brute force on the 25 queries with up to 6 tables. Results: `dp_pg_est.txt`. 1a: C_out 12,874.
- **18 Dec 2026:** step 6 done. `src/search/astar.py` (bottom-up A*, h_zero, Def. 4 edge weights, duplicate detection). Same C_out as DP on all 113 queries with PostgreSQL estimates. Total search time 1.5 s (DP: 33 s). Largest: 29b, 26,634 states expanded in 0.8 s. Results: `astar_pg_est.txt`.
- **18 Dec 2026:** step 7 mostly done. `src/search/pg_plan.py` saves PostgreSQL's plan for all 113 queries to `pg_plans/` (settings: defaults + `max_parallel_workers_per_gather = 0`; GEQO on, threshold 12) and scores them: `pg_plan_pg_est.txt`. 18 tests pass. With PostgreSQL estimates: 36 of 109 plans have the same C_out as DP; median PostgreSQL/DP ratio 1.23; worst 23a (about 19,500x). 60 of 113 plans are left-deep. **4 queries not scored:** 32a, 32b use an implied join predicate (`ml.movie_id = mk.movie_id`, from `= t1.id`) that the query graph does not have; 33a, 33b (GEQO) use real cross products with 1-row tables (`it2`, `kt2`). Fix to decide before step 8.
- **18 Dec 2026:** fixed the 4 open queries.
  - **Implied joins (step 2).** If a.x = b.y and c.z = b.y (the same column b.y), then a.x = c.z. PostgreSQL derives these ("equivalence classes") and uses them; our graph did not, so DP and A* searched fewer plans than PostgreSQL. `QueryGraph.add_implied_joins()` now adds them. 5 queries get one implied join each: 29a/b/c (`an.person_id = pi.person_id`), 32a/b (`mk.movie_id = ml.movie_id`). Sub-query SQL only adds an implied predicate when the written ones inside the set do not already give it, so the SQL of all 71,384 old sub-queries is unchanged (checked).
  - **Step 3 re-run** for those 5 queries: 22 new sub-queries (29a/b/c: 2 each, 32a/b: 8 each). Old estimates unchanged (checked). Total now 71,406.
  - **Steps 5 and 6 re-run** on all 113 queries. Only 32a and 32b change: C_out 101 → **78** (the plan now uses the mk ⋈ ml join). A* still matches DP on all 113.
  - **Cross products (step 4).** `c_out(plan, card, graph=g)` scores a disconnected set as the product of its connected parts (exact for true counts). Without `graph` it still raises KeyError, so DP and A* are unchanged. Only PostgreSQL's GEQO plans have cross products: 33a (2), 33b (1).
  - **Step 7 results** (`pg_plan_pg_est.txt`, PostgreSQL estimates): all 113 scored. 38 of 113 have the same C_out as DP. Median PostgreSQL/DP ratio 1.23; worst 23a (about 19,500x), 23c (3,500x), 18a, 7a (1,600x), 7b (530x). GEQO queries (20): median 3.2x, only 1 equal to DP. 60 of 113 plans are left-deep. 408 tests pass.
  - **For step 8:** `count/` files are not written yet, so they will include the 22 new sub-queries automatically.
  - Also: `join_order_benchmark/32b.sql` had 2 stray characters (`wa`) at the start, typed by accident at 19:42 on 18 Dec 2026. Removed.
- **18 Dec 2026:** step 8 script ready. `src/cardinality/collect_counts.py` builds the `COUNT(*)` SQL from the query graph (no `count/` files needed). Tested on 1a, 2a, 3a, 6a, 8a: resume, timeout then retry in a longer pass, and reconnect after the connection was killed all work. 1a full query: true 142 rows, PostgreSQL estimate 110. Settings per session: `work_mem = 256MB`, `temp_file_limit = 2GB` (disk is 97% full, 15 GB free; 4 workers x 2 GB stays under that). Run: `scripts/collect_baseline.sh counts`; check: `.venv/bin/python -m src.cardinality.collect_counts --report`.
- **20 Dec 2026:** step 8 run finished at 02:14 (started 22:01 on 18 Dec; 28 hours). 71,396 of 71,406 true counts. 111 of 113 queries complete. Missing 10: 29a (1, too big), 29c (9: 6 too big at 2 GB temp files, 3 timed out at 60 min). All 10 join `ci`, `mc`, `mi`, `mk` and `pi` (many rows per movie), so their true sizes are very large. Log: `logs/counts_2026-12-18_2201.log`.
- **20 Dec 2026:** decision (Kafka): **29a and 29c are left out of all results that use true counts** (step 9 onwards), so these results cover 111 queries. Reason: 10 of their sub-queries could not be counted (over 2 GB of temp files, or over 60 minutes). Results that use only PostgreSQL estimates still cover all 113. Removed the empty `count/` folder (step 8 builds the SQL in memory).
- **20 Dec 2026:** step 9 done. `src/search/run_search.py` saves full plans for DP and A* with `pg_est` (113 queries) and `true` (111). `src/results.py` scores every plan with true counts. 109 queries get a plan quality; 5a and 5b are reported separately (they return no rows and the oracle C_out is 0, so no ratio). Results (geometric mean / median / optimal): PostgreSQL 6.33 / 2.55 / 14 of 109; DP + PG estimates 2.71 / 1.56 / 22; A* + PG estimates 3.26 / 1.64 / 21. **Ties:** 37% of PostgreSQL's join estimates are 1 row (its minimum), so many plans tie under the estimates; DP and A* pick different tied plans with different true costs on 45 of 109 queries (29b: about 5,000x apart). q-error grows with the number of tables (median 1.7 for 2 tables, 540 for 10 or more). All checks pass.
