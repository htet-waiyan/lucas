# Uncertainty-Aware A* Join Ordering with Learned Cardinality Estimates

**Project proposal: draft for direction check (v0.2, 13 Dec 2026)**

Htet Wai Yan (student ID: 300689437)\
Supervisor: Dr Hui Ma\
AIML589, Master of Artificial Intelligence, Victoria University of Wellington

---

## 1 Problem

A query optimiser chooses the order in which a database joins its tables. To compare join orders, it needs **cardinality estimates**: guesses of how many rows each step returns. These guesses are often wrong by orders of magnitude, and Leis et al. (2015) showed that they are the main cause of slow plans.

Haffner and Dittrich (2023) treat join ordering as a shortest path problem and solve it with **A\***, a classic AI search method. A* finds the optimal join order much faster than dynamic programming on some query shapes. However, A* is optimal **only for the cardinalities it is given**, and their study uses exact cardinalities. With real estimates, A* trusts every estimate fully, so the "optimal" plan may be optimal only for the wrong numbers.

## 2 Gaps

- **Gap 1.** A* join ordering has been tested with exact cardinalities only. How much estimation errors hurt the plans it finds on real data is not known.
- **Gap 2.** Learned cardinality estimators are mostly studied with PostgreSQL's native optimiser, and they pass a single number (a point estimate) to the search (Han et al., 2021). Neo's authors also note that better average accuracy does not always give better plans (Marcus et al., 2019).
- **Gap 3.** Some learned estimators can report how uncertain they are. Using this uncertainty inside A* join ordering appears to be little studied.

## 3 Research Questions

- **RQ1** How much do cardinality estimation errors reduce the quality of the join orders found by A* on the Join Order Benchmark (JOB), compared with an oracle that uses true cardinalities? (Gap 1)
- **RQ2** Does an uncertainty-aware cost, built from a learned estimator, help A* find better or more robust join orders than point estimates? (Gaps 2, 3)
- **RQ3** For which queries does it help or hurt (for example, by number of joins, or by where the large estimation errors are), and why?

A negative answer to RQ2 is still a result: RQ1 and RQ3 explain it either way.

## 4 Proposed Method

![Overview of the proposed method.](figures/method_overview.png)

1. **Literature check.** Search for prior work on robust query optimisation, learned estimators with uncertainty, and learned estimates inside A*. Confirm Gap 3, or adjust the method.
2. **Baseline harness.** IMDb and JOB (113 queries) on PostgreSQL. A Python harness with dynamic programming (DP), A* (Haffner and Dittrich, 2023), and PostgreSQL's own optimiser. Cost model: **C_out** (the sum of the sizes of all intermediate results), as in Haffner and Dittrich.
3. **True cardinalities and oracle test (RQ1).** Collect true row counts for all connected sub-queries of each JOB query. Run A* with PostgreSQL's estimates and with true cardinalities, and measure the gap.
4. **Learned estimator with uncertainty.** A model that predicts a range of row counts for each sub-query. First choice: gradient-boosted trees with quantile regression (predicting, for example, the 10th, 50th and 90th percentiles). Train and test on different JOB query templates, so no test query is seen in training.
5. **Uncertainty-aware cost.** Build the cost of each join from the predicted range, for example the high estimate, or the middle estimate plus λ times the spread (λ sets how cautious the search is). This is still a fixed cost for each join, so **A* stays optimal for the new cost**.
6. **Experiments and analysis.** Answer RQ1 to RQ3.

## 5 Evaluation

| Method | Cardinalities used |
|---|---|
| PostgreSQL optimiser | PostgreSQL (native) |
| DP and A* | PostgreSQL estimates |
| DP and A* | learned, point estimate |
| A* (**proposed**) | learned, uncertainty-aware cost |
| DP and A* (**oracle**) | true cardinalities (upper bound) |

**Metrics.**

- **Plan quality (main):** the chosen plan's C_out computed with true cardinalities, divided by the oracle plan's C_out. 1 is best.
- **Real run time:** plans forced in PostgreSQL, median of several runs, with a time limit.
- **Robustness:** results for the worst 10% of queries, not only the average.
- **Optimisation time** of the search, and **q-error** of the estimator (reported, not the main goal).

Proposed and baseline methods are compared query by query with the Wilcoxon signed-rank test.

## 6 Timeline

| Dates | Work |
|---|---|
| 14 to 20 Dec 2026 | Literature check, baseline harness, true cardinalities, oracle test. Final proposal (Fri 18 Dec). |
| 21 Dec 2026 to 3 Jan 2027 | Holidays, light work: literature review chapter, first estimator. |
| 4 to 10 Jan 2027 | Estimator with uncertainty, uncertainty-aware cost in A*. Progress report (date to confirm). |
| 11 to 24 Jan 2027 | Main experiments and analysis. |
| 25 to 31 Jan 2027 | Write the remaining chapters. Full draft to Dr Ma (Fri 29 Jan). |
| 1 to 7 Feb 2027 | Revise. Submit the final report (Sun 7 Feb). |

## 7 Main Risks

- **The literature check finds the idea already published:** change the cost design, or focus on RQ1 and on learned estimates inside A*.
- **The oracle gap is small:** report it as the answer to RQ1, and focus on robustness for the worst queries.
- **Real run times are slow or noisy:** use plan quality (C_out) as the main metric, and run time on a subset of queries.

## References

- Immanuel Haffner and Jens Dittrich. Efficiently computing join orders with heuristic search. *Proc. ACM Manag. Data* 1(1), Article 73, 2023. doi: 10.1145/3588927.
- Yuxing Han et al. Cardinality estimation in DBMS: a comprehensive benchmark evaluation. *PVLDB* 15(4), 2021.
- Viktor Leis, Andrey Gubichev, Atanas Mirchev, Peter Boncz, Alfons Kemper, and Thomas Neumann. How good are query optimizers, really? *PVLDB* 9(3):204–215, 2015.
- Ryan Marcus, Parimarjan Negi, Hongzi Mao, Chi Zhang, Mohammad Alizadeh, Tim Kraska, Olga Papaemmanouil, and Nesime Tatbul. Neo: a learned query optimizer. *PVLDB* 12(11):1705–1718, 2019.
