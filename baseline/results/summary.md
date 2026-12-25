# Baseline results (step 9)

_Generated 20 Dec 2026 21:25 by `python -m src.results`._

Plan quality = C_out of the plan with **true** counts ÷ C_out of the oracle plan (DP with true counts). 1 is best.
109 JOB queries. Left out (missing true counts): 29a, 29c.
Reported separately (oracle C_out is 0, so no ratio): 5a, 5b.

## All queries (109)

| Method | Geo. mean | Median | 90th pct | Max | Optimal | Within 2x | Search time |
|---|---|---|---|---|---|---|---|
| PostgreSQL optimiser | 6.33 | 2.55 | 144.56 | 47,598 | 14 of 109 | 48 of 109 | – |
| DP + PG estimates | 2.71 | 1.56 | 9.67 | 47,598 | 22 of 109 | 64 of 109 | 13.0 s |
| A* + PG estimates | 3.26 | 1.64 | 15.36 | 47,598 | 21 of 109 | 63 of 109 | 0.9 s |
| DP + true (oracle) | 1.00 | 1.00 | 1.00 | 1.00 | 109 of 109 | 109 of 109 | 13.2 s |
| A* + true | 1.00 | 1.00 | 1.00 | 1.00 | 109 of 109 | 109 of 109 | 0.3 s |

## Small queries: under 12 tables (91)

| Method | Geo. mean | Median | 90th pct | Max | Optimal | Within 2x | Search time |
|---|---|---|---|---|---|---|---|
| PostgreSQL optimiser | 6.16 | 2.16 | 137.34 | 47,598 | 14 of 91 | 44 of 91 | – |
| DP + PG estimates | 2.77 | 1.46 | 11.26 | 47,598 | 22 of 91 | 57 of 91 | 0.4 s |
| A* + PG estimates | 2.93 | 1.56 | 11.26 | 47,598 | 21 of 91 | 57 of 91 | 0.0 s |
| DP + true (oracle) | 1.00 | 1.00 | 1.00 | 1.00 | 91 of 91 | 91 of 91 | 0.4 s |
| A* + true | 1.00 | 1.00 | 1.00 | 1.00 | 91 of 91 | 91 of 91 | 0.0 s |

## Large queries: 12 or more tables, PostgreSQL uses GEQO (18)

| Method | Geo. mean | Median | 90th pct | Max | Optimal | Within 2x | Search time |
|---|---|---|---|---|---|---|---|
| PostgreSQL optimiser | 7.31 | 3.62 | 145.10 | 1,070 | 0 of 18 | 4 of 18 | – |
| DP + PG estimates | 2.43 | 2.18 | 6.37 | 7.79 | 0 of 18 | 7 of 18 | 12.6 s |
| A* + PG estimates | 5.54 | 3.18 | 68.60 | 7,574 | 0 of 18 | 6 of 18 | 0.8 s |
| DP + true (oracle) | 1.00 | 1.00 | 1.00 | 1.00 | 18 of 18 | 18 of 18 | 12.8 s |
| A* + true | 1.00 | 1.00 | 1.00 | 1.00 | 18 of 18 | 18 of 18 | 0.3 s |

## Worst queries

DP + PostgreSQL estimates:

| Query | Tables | Quality | C_out (plan) | C_out (oracle) |
|---|---|---|---|---|
| 2c | 5 | 47,598 | 190,392 | 4 |
| 10c | 7 | 14,423 | 1,153,855 | 80 |
| 10b | 7 | 974.08 | 12,663 | 13 |
| 20a | 10 | 320.30 | 636,427 | 1,987 |
| 20b | 10 | 228.77 | 282,983 | 1,237 |

PostgreSQL optimiser:

| Query | Tables | Quality | C_out (plan) | C_out (oracle) |
|---|---|---|---|---|
| 2c | 5 | 47,598 | 190,392 | 4 |
| 10c | 7 | 27,815 | 2,225,170 | 80 |
| 30b | 12 | 1,070 | 448,439 | 419 |
| 10b | 7 | 974.08 | 12,663 | 13 |
| 13c | 9 | 746.24 | 460,432 | 617 |

## How wrong are PostgreSQL's estimates? (q-error over all sub-queries)

q-error = max(estimate / true, true / estimate), with both at least 1. 1 is perfect.

| Tables in sub-query | Sub-queries | Median | 90th pct | Max |
|---|---|---|---|---|
| 1 | 933 | 1.00 | 1.43 | 208.50 |
| 2 | 1,273 | 1.67 | 48.14 | 45,290 |
| 3 | 2,486 | 2.57 | 97.84 | 106,492 |
| 4 | 4,004 | 5.72 | 265.48 | 282,059 |
| 5 to 6 | 11,649 | 26.08 | 1,911 | 1,791,531 |
| 7 to 9 | 16,828 | 227.29 | 16,059 | 8,163,936 |
| 10 or more | 7,699 | 540.00 | 43,579 | 16,327,872 |
| **All** | 44,872 | 57.25 | 9,109 | 16,327,872 |

## Queries with an oracle C_out of 0

These queries return no rows on this data, and the best plan reaches an empty intermediate result at its first join, so every later step is empty too. The ratio is undefined. C_out with true counts:

| Query | PostgreSQL optimiser | DP + PG estimates | A* + PG estimates | DP + true (oracle) | A* + true |
|---|---|---|---|---|---|
| 5a | 0 | 2,694 | 2,694 | 0 | 0 |
| 5b | 0 | 0 | 0 | 0 | 0 |

## Notes

- Search time is the time of the join order search only (DP or A*), with the cardinalities already loaded.
- **Ties.** DP and A* with estimates always find the same *estimated* cost, but their plans have different *true* costs on 45 of 109 queries. They pick different plans among plans that tie under the estimates, and break ties differently. Main cause: PostgreSQL estimates 16,088 of 43,939 join sub-queries (37%) at 1 row, its minimum, so many plans get the same estimated cost. The DP vs A* difference in plan quality is tie-breaking, not search quality.
- **Small oracle costs give extreme ratios.** 2c, 10b and 32a return no rows, so their oracle C_out is very small (2c: 4). Use the geometric mean and median for the overall picture.
- PostgreSQL's plans for 33a and 33b use cross products (GEQO). DP and A* never do.
- Checks: all passed.
