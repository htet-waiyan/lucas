 # Uncertainty-Aware Join Ordering: Using Learned Cardinality Estimates in A* and Genetic Algorithm Search

**Project proposal (DRAFT v0.1, 12 Dec 2026)**

Htet Wai Yan (student ID: TBD)
Supervisor: Dr Hui Ma
Master of Artificial Intelligence, Victoria University of Wellington (AIML589, T3 2026)

> **Draft notes (remove before sending to Dr Ma)**
> - Format follows the school's sample proposal ([proposal_sample.pdf](../../reading_list/proposal_sample.pdf)): about 3 to 4 pages plus references.
> - Due to Dr Ma, with the baseline, by **Sun 13 Dec 2026**.
> - References marked **[to verify]** have not been checked yet. Check each one before sending.
> - The novelty claim depends on Step 0 (novelty check). If Step 0 finds the same idea already published, change the method (see Section 7, "Fallback options").

---

## Abstract

A query optimiser picks the order in which a database joins its tables. The choice depends on cardinality estimates: guesses of how many rows each step returns. These guesses are often wrong by orders of magnitude, and bad guesses are the main cause of slow plans (Leis et al., 2015). Recent search methods, such as A* for join ordering (Haffner and Dittrich, 2023), find the optimal join order very quickly, but they assume the cardinalities are exact. In practice they are not, so an "optimal" plan may be optimal only for the wrong numbers. This project uses a machine learning model to predict cardinalities **together with a measure of how uncertain each prediction is**. The search (A* and a genetic algorithm) then uses an uncertainty-aware cost, which prefers plans that stay cheap even if the estimates are wrong. The method is tested on the Join Order Benchmark (JOB) against PostgreSQL, against the same searches with standard estimates, and against an oracle that uses true cardinalities. The project aims to show whether, and for which queries, using uncertainty inside the search gives better and more robust join orders.

---

## 1 Introduction

Databases answer SQL queries by building an **execution plan**: a tree of steps that scans tables and joins them. The same query can be run by many plans, and the fastest can be thousands of times faster than the slowest (Leis et al., 2015). The **query optimiser** chooses the plan. It has three parts that work in a loop:

1. **Plan enumeration (search):** proposes candidate join orders.
2. **Cardinality estimation:** predicts how many rows each sub-plan returns.
3. **Cost model:** turns these row counts into a cost, so the search can keep the cheapest plan.

Leis et al. (2015) showed that the cardinality estimates are the weakest of the three. Errors grow quickly as more tables are joined, and they cause most bad plans.

Two lines of work try to fix this:

- **Better search.** Haffner and Dittrich (2023) treat join ordering as a shortest path problem and solve it with A*, a classic AI search method. A* finds the optimal plan up to about 10 times faster than dynamic programming on some query shapes. Genetic algorithms (GAs) are another search option, used in PostgreSQL (GEQO) and in Dr Ma's group.
- **Learned estimation and learned optimisers.** Machine learning models can estimate cardinalities better than histograms (Kipf et al., 2019; Han et al., 2021). Learned optimisers such as Neo (Marcus et al., 2019), Bao (Marcus et al., 2021) and Balsa (Yang et al., 2022) learn plan quality directly.

These lines rarely meet. A* gives an optimality guarantee, but only for the cardinalities it is given, and Haffner and Dittrich test it with exact cardinalities. Learned optimisers handle real data, but they give up any guarantee and are costly to train. Neo's authors also note that better average estimation accuracy does not always lead to better plans (Marcus et al., 2019). This project sits between the two lines: it keeps classic, explainable search and makes it aware of how reliable each estimate is.

---

## 2 Problem and Aims

**The problem.** Search methods for join ordering choose the plan with the lowest *estimated* cost. When the cardinality estimates are wrong, the estimated cost is wrong, and the chosen plan can be slow. A* makes this sharper: it returns the plan that is provably best for the estimates, so it trusts bad estimates fully.

**Working definitions.**
- **Cardinality:** the number of rows a (sub-)query returns.
- **q-error:** max(estimate / true, true / estimate). 1 is perfect.
- **Uncertainty:** a learned estimate given as a range (for example, a low, middle and high value) instead of one number.
- **Plan quality:** the cost of the chosen plan *measured with the true cardinalities*, and its real run time in PostgreSQL.
- **Oracle:** the same search given the true cardinalities. It shows the best result any estimator could reach.

**Gaps.**
- **Gap 1.** A* for join ordering has been tested with exact cardinalities only (Haffner and Dittrich, 2023). How much estimation errors hurt the plans it finds on real data is not known.
- **Gap 2.** Learned cardinality estimators are usually judged by accuracy (q-error), not by the plans they lead to (Marcus et al., 2019; Han et al., 2021). Their use inside exact search (A*) and evolutionary search (GA) is little studied.
- **Gap 3.** Some learned estimators can report uncertainty, and robust query optimisation has used uncertainty with classic optimisers [to verify, Step 0]. Using learned uncertainty inside A* and GA join ordering appears not to have been studied [to verify, Step 0].

**Research questions.**

- **RQ1** How much do cardinality estimation errors reduce the quality of join orders found by A* and a GA on JOB, compared with the oracle? (Gap 1)
- **RQ2** Does an uncertainty-aware cost, built from a learned estimator, give better or more robust join orders than point estimates, for A* and for a GA? (Gaps 2, 3)
- **RQ3** For which queries does it help or hurt (for example, by number of joins, or by where the large estimation errors are), and why? (Gaps 2, 3)

A negative answer to RQ2 is still a result. RQ1 and RQ3 explain it either way.

**Aims.**
- **A1** Build a test harness: JOB on PostgreSQL, true cardinalities for all JOB sub-queries, a cost model, and A*, GA and baseline searches.
- **A2** Train a learned cardinality estimator that outputs an uncertainty range.
- **A3** Design an uncertainty-aware cost and use it in A* and the GA.
- **A4** Evaluate on JOB and answer RQ1 to RQ3.

---

## 3 Proposed Solution

**Overview.**

```
query ──► search (A* or GA) ──► candidate sub-plan
              ▲                       │
              │                       ▼
              │         learned estimator: low / mid / high rows
              │                       │
              │                       ▼
              └──── uncertainty-aware cost (e.g. cost at a high quantile)
                                      │
best plan ──► forced in PostgreSQL with pg_hint_plan ──► real run time
```

The search, estimator and cost model stay separate parts. The new part is the **uncertainty-aware cost**, which links the estimator's uncertainty to the search.

**Step 0: Novelty check (by Fri 18 Dec 2026).** Search for prior work on (a) uncertainty or robustness in query optimisation, (b) learned estimators with uncertainty, and (c) learned estimates inside A* or GA join ordering. Possible starting points: robust optimisation (Babcock and Chaudhuri, 2005) [to verify], deep ensembles for cardinality estimation (Fauce, Liu et al., 2021) [to verify], and Flow-Loss (Negi et al., 2021) [to verify]. Confirm Gap 3 or change the method.

**Step 1: Baseline harness (A1).** Load IMDb into PostgreSQL and run JOB (113 queries). Build a Python harness that reads each query's join graph and runs:
- DP (dynamic programming, optimal under the cost model),
- A* (Haffner and Dittrich, 2023), with the h_zero heuristic first,
- a GA, based on the past student's work in Dr Ma's group,
- PostgreSQL's own optimiser as a reference.

Cost model: **C_out** (the sum of all intermediate result sizes), as used by Haffner and Dittrich. It depends only on cardinalities, so the effect of the estimates is easy to see.

**Step 2: True cardinalities and the oracle test (A1, RQ1).** For every connected sub-query of each JOB query, run `SELECT COUNT(*)` to get the true cardinality, with a time limit for very large ones. Then run each search with (a) PostgreSQL's estimates and (b) true cardinalities. The gap between (a) and (b) shows how much room there is for a better estimator. This gives the first answer to RQ1.

**Step 3: Learned estimator with uncertainty (A2).** Train a model that maps a sub-query to a range of cardinalities. First choice: gradient-boosted trees with **quantile regression** (predicting, for example, the 10th, 50th and 90th percentile of log-cardinality). Inputs: tables, join edges, and filter predicates, plus PostgreSQL's own estimate as a feature. An ensemble of models is a second option for uncertainty. A graph neural network over the join graph is optional work. To avoid leaking test answers, split by JOB **query template** (the number in "13a", "13b") with cross-validation, so no test template is seen in training.

**Step 4: Uncertainty-aware cost (A3).** Define the cost of a join step from the estimator's range, for example:
- **Quantile cost:** use the high quantile (a cautious view), or
- **Mean plus risk:** middle estimate plus λ × spread, where λ sets how cautious the search is.

Because this is still a fixed cost per join step, A* stays exact for the new cost (h_zero remains admissible). So the project keeps A*'s guarantee, stated for the robust cost. The GA uses the same cost as its fitness.

**Step 5: Experiments (A4).** Run all methods on JOB with each cardinality source (PostgreSQL, learned point estimate, learned with uncertainty, true). Force the chosen plans in PostgreSQL with **pg_hint_plan** and measure run time. Repeat GA runs with different seeds.

**Step 6: Analysis and writing.** Answer RQ1 to RQ3 (Section 4). Write the report throughout, with Chapter 2 (literature review) also counting for AIML501.

**Optional work (if time allows).** A learned heuristic for A* (fast but not admissible), compared with h_zero; a GNN estimator; a second benchmark (for example STATS-CEB from Han et al., 2021); and how the method behaves after the data changes (drift).

---

## 4 Evaluation

**Correctness checks.** DP and A* must return plans with the same C_out cost when given the same cardinalities. Harness cardinalities must match PostgreSQL `EXPLAIN ANALYZE` counts on sample queries.

**Methods compared.**

| Search | Cardinality source |
|---|---|
| PostgreSQL optimiser | PostgreSQL (native) |
| DP, A*, GA | PostgreSQL estimates |
| DP, A*, GA | learned, point estimate (median) |
| A*, GA | learned, uncertainty-aware cost (**proposed**) |
| DP, A*, GA | true cardinalities (**oracle**, upper bound) |

**Metrics.**
- **Plan quality (main):** C_out of the chosen plan, recomputed with true cardinalities, divided by the oracle plan's C_out. This is close to the P-error idea in Han et al. (2021). 1 is best.
- **Real run time:** median of several runs in PostgreSQL with warm cache, with a time limit per query.
- **Optimisation time:** time spent by the search.
- **Estimator accuracy:** q-error (median, 95th percentile, max), reported but not the main goal.

**RQ1.** Plan quality and run time with PostgreSQL estimates vs the oracle, per query and in total, grouped by number of joins.

**RQ2.** Proposed vs point-estimate methods, paired by query, with the Wilcoxon signed-rank test. Robustness: the worst 10% of queries (tail), not only the average. Sensitivity to λ or the chosen quantile.

**RQ3.** Per-query analysis: queries that improve or get worse, linked to the number of joins and to the sub-plans with the largest estimation errors and widest uncertainty.

---

## 5 Timeline

| Dates | Work | Deliverable |
|---|---|---|
| 7 to 13 Dec 2026 | Steps 1 to 2 started: harness, DP, A*, simple GA, true cardinalities | **Baseline + this proposal (Sun 13 Dec)** |
| 14 to 20 Dec 2026 | Step 0 novelty check; oracle test; GA from past student's work; outline Chapter 2 | Final proposal (Fri 18 Dec) |
| 21 Dec 2026 to 3 Jan 2027 | Holidays, light work: Chapter 2 draft; first estimator (Step 3) | Chapter 2 draft |
| 4 to 10 Jan 2027 | Step 3 to 4: estimator with uncertainty; robust cost in A* and GA | Progress report (Fri 8 Jan, to confirm) |
| 11 to 24 Jan 2027 | Step 5: main experiments; Step 6 analysis | All results |
| 25 to 31 Jan 2027 | Write remaining chapters | Full draft to Dr Ma (Fri 29 Jan) |
| 1 to 7 Feb 2027 | Revise and proofread | **Final report (Sun 7 Feb)** |
| 8 to 19 Feb 2027 | Presentation | Presentation |

---

## 6 Resources and Ethics

**Software and data.** PostgreSQL with pg_hint_plan, Python (scikit-learn or LightGBM; PyTorch only if the GNN option is used). JOB queries (github.com/gregrahn/join-order-benchmark) and the IMDb data, as sent by Dr Ma. Code in a Git repository.

**Hardware.** My own computer. The ECS grid if real-time runs are too slow (to confirm). No budget needed.

**Ethics.** No human participants or personal data. IMDb data is used under its non-commercial licence for research. I will confirm with Dr Ma that no ethics approval is needed.

---

## 7 Risks

| Risk | Plan |
|---|---|
| Step 0 finds the idea already published | Change the cost design or focus on the A* / GA comparison under learned estimates (Gaps 1, 2) |
| Oracle gap is small (better estimates cannot help much) | Report it as the answer to RQ1; focus on robustness (tail queries) |
| True cardinalities too slow to collect for large sub-queries | Time limit; mark as "very large"; use JOB sub-query sets released by others if available [to verify] |
| Real run times too slow or noisy | Use C_out plan quality as the main metric; run time on a subset |
| Past student's GA code not available | Write a simple permutation GA (like GEQO) |

**Fallback options.** If the uncertainty-aware cost gives no gain, the project still answers RQ1 and RQ3 and gives the first study of A* and GA join ordering with learned estimates on JOB.

---

## References

- Brian Babcock and Surajit Chaudhuri. Towards a robust query optimizer: a principled and practical approach. SIGMOD 2005. **[to verify]**
- Immanuel Haffner and Jens Dittrich. Efficiently computing join orders with heuristic search. *Proc. ACM Manag. Data* 1(1), Article 73, 2023. doi: 10.1145/3588927.
- Yuxing Han et al. Cardinality estimation in DBMS: a comprehensive benchmark evaluation. *PVLDB* 15(4), 2021. **[to verify year and pages]**
- Andreas Kipf, Thomas Kipf, Bernhard Radke, Viktor Leis, Peter Boncz, and Alfons Kemper. Learned cardinalities: estimating correlated joins with deep learning. CIDR 2019. **[to verify]**
- Viktor Leis, Andrey Gubichev, Atanas Mirchev, Peter Boncz, Alfons Kemper, and Thomas Neumann. How good are query optimizers, really? *PVLDB* 9(3):204–215, 2015.
- Jie Liu et al. Fauce: fast and accurate deep ensembles with uncertainty for cardinality estimation. *PVLDB* 14(11), 2021. **[to verify]**
- Ryan Marcus, Parimarjan Negi, Hongzi Mao, Chi Zhang, Mohammad Alizadeh, Tim Kraska, Olga Papaemmanouil, and Nesime Tatbul. Neo: a learned query optimizer. *PVLDB* 12(11):1705–1718, 2019.
- Ryan Marcus, Parimarjan Negi, Hongzi Mao, Nesime Tatbul, Mohammad Alizadeh, and Tim Kraska. Bao: making learned query optimization practical. SIGMOD 2021. **[to verify authors]**
- Parimarjan Negi et al. Flow-Loss: learning cardinality estimates that matter. *PVLDB* 14(11), 2021. **[to verify]**
- Patricia G. Selinger, Morton M. Astrahan, Donald D. Chamberlin, Raymond A. Lorie, and Thomas G. Price. Access path selection in a relational database management system. SIGMOD 1979.
- Zongheng Yang, Wei-Lin Chiang, Sifei Luan, Gautam Mittal, Michael Luo, and Ion Stoica. Balsa: learning a query optimizer without expert demonstrations. SIGMOD 2022. **[to verify authors]**
- Past student's GA/GP thesis (Dr Ma's group). **[add full reference from the hard copy]**

---

## Appendix (not for Dr Ma): open questions to raise

1. Is an uncertainty-aware cost "new method" enough for the 589 novelty criterion?
2. A* only, or A* and GA both as main methods? (Both doubles the experiments.)
3. C_out as the main cost model, with real run time on a subset: acceptable?
4. Can I get the past student's GA/GP code?
5. Progress report date and format.
