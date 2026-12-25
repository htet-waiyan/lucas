# Re-run of Qi's GP code (SQLGP-JoinOrder)

_Run on 21 Dec 2026._

Code: https://github.com/LIUQI1010/SQLGP-JoinOrder (commit 5ed9553), cloned to `../../SQLGP-JoinOrder/`. Dr Ma shared the link and asked Kafka to run it.

## What was run

- Python 3.13 venv (`SQLGP-JoinOrder/.venv`), packages from `requirements.txt`. All 9 unit tests pass.
- JOB: all 33 queries (1a to 33a), SQLGP + baseline GP + DP, seeds 1 to 30.
- TPC-H: 4 queries, seeds 1 to 10.
- Output: `SQLGP-JoinOrder/runs_rerun/` (Qi's stored `results/` left unchanged).
- Summaries: `runs_rerun/job/summary.csv`, `runs_rerun/tpch/summary.csv`.
- Run time: about 12 minutes with 8 queries in parallel.

## Does it reproduce Qi's stored results?

Partly. The README already warns that the stored results came from older versions of the code.

- DP cost: the same for all 32 JOB queries with stored results.
- Per-seed best cost matches exactly for 1,424 of 1,920 JOB runs (74%) and 71 of 80 TPC-H runs.
- Small queries (4 to 8 tables) match almost fully. Most differences are in the larger queries (21a to 30a) and in the baseline GP.
- Main conclusion is mostly the same: SQLGP is a little better than the baseline GP (about 0.1% to 1.5%) on small queries, and often worse on large ones.
  - Significantly better (Wilcoxon p < 0.05): 15 queries stored, 13 in the re-run.
  - Significantly worse: 12 stored, 13 in the re-run.
- **Changed results:**
  - **23a:** stored +10.2% (SQLGP wins 30/30), re-run −71.8% (SQLGP loses 28/30).
  - **19a:** stored −112.6%, re-run −23.2%.
  - **29a:** stored −7.9%, re-run −14.8%.
  - **TPC-H q4:** stored 0.0%, re-run +18.9%.
- 26a now runs (it had no stored results): SQLGP is −56% worse than the baseline GP on the median.

## Things to know before using it as our GA/GP baseline

1. **Join-only queries.** The JOB SQL files keep only the joins. All `WHERE` filters are removed. Our baseline uses all 113 JOB queries with filters.
2. **Simple cardinality model.** One fixed selectivity per foreign-key edge, taken from full tables and multiplied as if independent. Estimates often fall far below 1 row (13a DP plan: 3×10⁻¹³ rows).
3. **So cross products look cheap.** The GP plans "beat" DP on 11a to 13a, 15a and 21a to 31a only because they use cross products, which DP does not consider. This is an artefact of the estimates, not a real gain.
4. **Hand-tuned cost model.** Extra penalty and bonus terms (depth, table size, and so on). Costs cannot be compared with PostgreSQL or with our A*/DP costs.
5. **Unstable on large queries.** SQLGP mean cost is huge on some queries (for example 29a mean 3×10¹²) because some seeds end on a cross-product plan.

## Suggested use (to confirm with Dr Ma)

Reuse Qi's GP operators (the `sqlgp` and `baseline` variants), but give them our cardinalities (PostgreSQL estimates, learned estimates, true counts) and our cost model, on the same 113 queries. Then GP, DP and A* are compared under the same conditions.
