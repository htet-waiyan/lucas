# Build note: DP join ordering (baseline step 5)

_Written 17 Dec 2026. Sources: Selinger et al. (1979) for the idea; Moerkotte and Neumann (2006) for DPsize, DPsub and DPccp pseudocode. Haffner and Dittrich (2023) use DPccp as their DP baseline._

## What you are building

One function in `src/search/dp.py`:

| Function | Input | Output |
|---|---|---|
| `dp(graph, card)` | a query graph (step 2) + a cardinality source (step 3) | the cheapest plan (a nested tuple) and its cost |

DP is the **reference** for A*: on every query, A* must find a plan with the same C_out.

## The idea in one line

**The cheapest plan for a set of tables is built from the cheapest plans of its two parts.** So solve small sets first, store each answer, and reuse it.

This works because of C_out: the cost of building a set S depends only on how S was built, never on what is joined later. This is called the **principle of optimality**.

## The DP table

`best[S]` = (cost, plan) for the cheapest plan that joins exactly the tables in S.

```
best[{t}] = (0, "t")                                   for each single table

best[S]   = min over splits S = S1 ∪ S2 of
            best[S1].cost + best[S2].cost + edge_weight(S1, S2)
```

A split is **valid** only if:

1. S1 and S2 are both non-empty and do not overlap.
2. S1 and S2 are each connected, so both are already in `best`.
3. A join predicate links S1 and S2. Otherwise the split is a cross product.

**Order matters:** fill `best` from small sets to large sets, so `best[S1]` and `best[S2]` always exist before `best[S]`. `graph.connected_subsets()` already returns subsets in this order.

## Worked example: query 1a (PostgreSQL estimates)

Graph: `ct ── mc ── t`, `mc ── mi_idx`, `t ── mi_idx`, `mi_idx ── it`.

| Size | S | Valid splits | best[S] | Winning split |
|---|---|---|---|---|
| 1 | each table | – | 0 | – |
| 2 | ct-mc | 1 | 4,641 | ct \| mc |
| 2 | it-mi_idx | 1 | 12,213 | it \| mi_idx |
| 3 | it-mc-mi_idx | 2 | 12,213 + 0 + 441 = 12,654 | it-mi_idx \| mc |
| 4 | ct-it-mc-mi_idx | 3 | 0 + 12,654 + 110 = 12,764 | ct \| it-mc-mi_idx |
| 5 | all five | 5 | 12,764 + 0 + 110 = **12,874** | ct-it-mc-mi_idx \| t |

(Selected rows. DP fills all 19 subsets.)

All 5 splits of the full query:

| Split | Cost (Def. 2) |
|---|---|
| **ct-it-mc-mi_idx \| t** | **12,874** |
| ct \| it-mc-mi_idx-t | 13,205 |
| ct-mc-t \| it-mi_idx | 21,605 |
| ct-mc-mi_idx-t \| it | 21,839 |
| ct-mc \| it-mi_idx-t | 29,177 |

Optimal plan: `(ct ⋈ ((it ⋈ mi_idx) ⋈ mc)) ⋈ t`, C_out = **12,874**.

## Code sketch (DPsub over connected subsets)

```python
from src.core.cost import edge_weight

def dp(g, card):
    all_tables = frozenset(g.relations)
    edges = g.edges()

    def linked(s1, s2):
        return any(frozenset((a, b)) in edges for a in s1 for b in s2)

    best = {}                                     # S -> (cost, plan)
    for S in g.connected_subsets():               # small to large
        if len(S) == 1:
            best[S] = (0, next(iter(S)))
            continue
        items = sorted(S)
        first, rest = items[0], items[1:]
        for mask in range(2 ** len(rest) - 1):    # every S1 that contains `first`
            S1 = frozenset([first] + [rest[i] for i in range(len(rest)) if mask >> i & 1])
            S2 = S - S1
            if S1 in best and S2 in best and linked(S1, S2):
                cost = best[S1][0] + best[S2][0] + edge_weight(S1, S2, all_tables, card)
                if S not in best or cost < best[S][0]:
                    best[S] = (cost, (best[S1][1], best[S2][1]))
    return best[all_tables]
```

Notes on the sketch:

- **`first` is always in S1.** This lists each split once. Otherwise you would try both {A}|{B} and {B}|{A}, which give the same cost.
- **`S1 in best`** checks that S1 is connected (only connected subsets are in `best`). The same goes for S2.
- **`edge_weight` is Def. 4**, so the cost DP returns excludes the final result. Report `c_out(plan, card)` (Def. 2) for the full cost. Both pick the same plan.
- **Bushy plans:** both S1 and S2 can have several tables, so DP finds bushy plans as well as left-deep ones.

## How fast it is (tested on 17 Dec 2026)

| Query | Tables | Connected subsets | Valid splits | Time |
|---|---|---|---|---|
| 1a | 5 | 19 | 32 | < 0.01 s |
| 29a | 17 | 13,246 | 222,882 | 9.5 s |

29a is the largest JOB query, so all 113 queries should take about a minute. That is fine for a baseline. If you need it faster later, store sets as **bitmasks** (integers) instead of frozensets, or switch to **DPccp** (Moerkotte and Neumann 2006). DPccp makes only the valid splits, instead of trying every split and throwing most away.

## Tests (put in `tests/test_dp.py`)

1. **1a with PostgreSQL estimates:** `c_out(plan, pg) == 12874`.
2. **The plan is complete:** `tables(plan) == all tables of the query`.
3. **No cross products:** `c_out(plan, pg)` does not raise a `KeyError` (every join in the plan is in the cards file).
4. **DP beats or equals any plan you write by hand:** for 1a, 12,874 ≤ plan A (17,308) and ≤ plan C (29,177).
5. **Brute force check on small queries:** for queries with 4 or 5 tables, list every plan, score each with `c_out`, and check that DP's cost equals the minimum. This is the strongest test.
6. **All 113 queries:** DP returns a complete plan for each.

## Pitfalls

- **Wrong order:** if you fill `best` in the wrong order, `best[S1]` may be missing and good splits get skipped silently. Always go small to large.
- **Def. 2 vs Def. 4:** DP's own cost excludes the final result. Don't compare it directly with `c_out()`.
- **Ties:** two plans can have the same cost. Your DP and your A* may return different plans with the **same cost**. That is fine. Compare costs, not plans.
- **"Optimal" means optimal for these cardinalities.** With PostgreSQL estimates, DP's plan is optimal only for the estimates. Score it with the true counts (step 8) to see how good it really is. That gap is RQ1.
- **Tiny estimates:** with PostgreSQL estimates, 29a's best plan has C_out = 16. PostgreSQL thinks almost every join returns about 1 row. Leis et al. (2015) show that this kind of underestimate is common on JOB. Expect large errors once the true counts are in.

## Done when

- `tests/test_dp.py` passes, including the brute force check.
- DP runs on all 113 queries, with PostgreSQL estimates, in about a minute.
- You can explain the 1a table above in your own words.
- Next: step 6 (A*). It must give the same costs as DP on every query.
