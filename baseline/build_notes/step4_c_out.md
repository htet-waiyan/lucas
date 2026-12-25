# Build note: C_out cost function (baseline step 4)

_Written 16 Dec 2026. Source: Haffner and Dittrich (2023), §5.1 "From DBMS Cost Model to Edge Weights" (Def. 2, 3, 4)._

## What you are building

Two small functions in `src/core/cost.py`:

| Function | Input | Output | Used by |
|---|---|---|---|
| `c_out(plan, card)` | one complete plan + a cardinality source | the plan's total cost (one number) | scoring plans (step 9) |
| `edge_weight(s1, s2, all_tables, card)` | the two pieces one join merges + a cardinality source | the cost of that one join | DP and A* (steps 5 and 6) |

C_out **does not search**. It only prices a plan. DP and A* do the searching, and they call the edge weight many times.

## The idea in one line

**Cost of a plan = the sum of the row counts of all its intermediate results.** Reading a base table is free.

## The three definitions in plain words

**Def. 2: whole plan (recursive).**

```
C_out(T) = 0                                if T is a single table
C_out(T) = |T| + C_out(T1) + C_out(T2)      if T = T1 ⋈ T2
```

- C_out(T1) + C_out(T2) pays for building the two inputs.
- |T| pays for the last join, the one that creates T.
- Without |T| every plan would cost 0, because tables cost 0.

**Def. 3: one edge.** The cost of one join = the rows it produces: `|S1 ⋈ S2|`. Adding Def. 3 along a path gives exactly Def. 2.

**Def. 4: one edge, used in search.** The same as Def. 3, except **the last join (the one that creates all the tables) costs 0**.

- Why it is safe: every plan ends with the same final result, so dropping it lowers every plan by the same amount. The best plan stays the best.
- Why it helps: in bottom-up A*, goal entries no longer look worse than partial paths that still have to pay the final join. A* stops sooner (paper, Table 4).

**Rule for your code:** use Def. 4 inside DP and A*. Use Def. 2 to report and score plans.

## Data you already have

`baseline/cards/<query>.json` maps a sorted, dash-joined set of aliases to its row counts:

```json
"ct-mc": {"pg_est": 4641, "true": null}
```

So the cost of any piece is one dictionary lookup. Pick the source with:

```python
pg   = {k: v["pg_est"] for k, v in cards.items()}   # PostgreSQL estimates
true = {k: v["true"]   for k, v in cards.items()}   # true counts (after step 8)
```

## Plan representation

A plan is a nested tuple. A string is a table, and a pair is a join:

```python
"ct"                                  # a table
("ct", "mc")                          # ct ⋈ mc
(((("ct", "mc"), "mi_idx"), "it"), "t")   # left-deep: each join adds one table
(("ct", "mc"), (("it", "mi_idx"), "t"))   # bushy: both inputs can be joins
```

## Code sketch

```python
def tables(plan) -> frozenset[str]:
    """All table aliases in a plan."""
    if isinstance(plan, str):
        return frozenset([plan])
    left, right = plan
    return tables(left) | tables(right)


def key(aliases) -> str:
    """Same key format as the cards files."""
    return "-".join(sorted(aliases))


def c_out(plan, card) -> float:
    """Def. 2. Total cost of one complete plan."""
    if isinstance(plan, str):                 # a table: free
        return 0
    left, right = plan                        # a join
    return card[key(tables(plan))] + c_out(left, card) + c_out(right, card)


def edge_weight(s1, s2, all_tables, card) -> float:
    """Def. 4. Cost of one join that merges pieces s1 and s2."""
    merged = frozenset(s1) | frozenset(s2)
    if merged == frozenset(all_tables):       # the last join is free
        return 0
    return card[key(merged)]
```

## Tests (query 1a, PostgreSQL estimates)

Check these by hand first, then put them in `tests/test_cost.py`.

| Plan | Intermediate results | C_out (Def. 2) |
|---|---|---|
| A: `(((ct ⋈ mc) ⋈ mi_idx) ⋈ it) ⋈ t` | 4,641 + 12,447 + 110 + 110 | **17,308** |
| B: `(((it ⋈ mi_idx) ⋈ mc) ⋈ ct) ⋈ t` | 12,213 + 441 + 110 + 110 | **12,874** |
| C (bushy): `(ct ⋈ mc) ⋈ ((it ⋈ mi_idx) ⋈ t)` | 4,641 + 12,213 + 12,213 + 110 | **29,177** |

More checks:

1. A single table costs 0: `c_out("ct", pg) == 0`.
2. The sum of Def. 4 edge weights along plan A = 17,308 − 110 = **17,198**.
3. The table order inside a join does not matter: `c_out(("mc", "ct"), pg) == c_out(("ct", "mc"), pg) == 4641`.
4. Plan B is cheaper than plan A under both Def. 2 and Def. 4 (the final 110 cancels out).

## Pitfalls

- **Key order:** always sort aliases before the lookup. `"mc-ct"` is not in the file, but `"ct-mc"` is.
- **Missing key = cross product.** If a lookup fails, the plan joins two pieces that no join predicate links. That is a bug in the plan or in the search, not in C_out. Let it raise a `KeyError`. Don't hide it.
- **Aliases with underscores** (`mi_idx`) are fine, because the separator is `-`.
- **Do not mix sources:** search with `pg`, then score the chosen plan with `true`. Never score with the same estimates you searched with, or every method will look "optimal".

## Done when

- `tests/test_cost.py` passes with the numbers above.
- You can explain why plan B beats plan A in 1a, using the table.
- Next: step 5 (DP), which calls `edge_weight` for every pair of pieces it joins.
