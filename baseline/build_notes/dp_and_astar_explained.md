# DP and A* explained step by step (with query 1a)

_Written 17 Dec 2026, from our walkthrough sessions. All numbers are real: PostgreSQL estimates for JOB query 1a, from `baseline/cards/1a.json`, checked by running the code._

Related build notes: [step4_c_out.md](step4_c_out.md), [step5_dp.md](step5_dp.md). Paper: Haffner and Dittrich (2023), §2.2 (states and edges), §3 (A*), §4.3 and §4.4 (duplicates), §5.1 (cost).

---

## Part 0: the setting

### Query graph vs query plan

| | What it is | Example (1a) |
|---|---|---|
| **Query graph** (input) | *Which* tables can be joined. No order. | 5 tables, 5 edges |
| **Query plan** (output) | *One order* to run the joins. | `(ct ⋈ ((it ⋈ mi_idx) ⋈ mc)) ⋈ t` |

```
query graph  ──►  search (DP or A*)  ──►  query plan
```

### The query graph of 1a

Each edge comes from one join predicate in the WHERE clause of `1a.sql`:

| Join predicate | Edge |
|---|---|
| `ct.id = mc.company_type_id` | ct–mc |
| `t.id = mc.movie_id` | mc–t |
| `t.id = mi_idx.movie_id` | t–mi_idx |
| `mc.movie_id = mi_idx.movie_id` | mc–mi_idx |
| `it.id = mi_idx.info_type_id` | it–mi_idx |

```
ct ── mc ── t ── mi_idx ── it
       │           │
       └───────────┘
```

Filters (like `ct.kind = 'production companies'`) use only one table, so they are not edges. They affect the row counts, and those are already in the cards file.

### The cost rule (C_out)

The cost of a join = the rows it produces. The cost of a plan = the sum over all its joins. Reading a table costs 0. Both DP and A* use this rule; they differ only in **the order in which they try things**.

---

## Part 1: DP

### Concept 1: the DP table

A dictionary. One row per **connected set of tables** (19 rows for 1a).

```python
best[S] = (cost, plan)    # cheapest known way to join exactly the tables in S
```

Single tables are filled at once: cost 0, plan = the table itself.

| S | cost | plan |
|---|---|---|
| {ct} | 0 | `ct` |
| … (the other 4 tables) | 0 | … |
| {ct, mc} | ? | ? |
| … (16 more) | ? | ? |
| {ct, it, mc, mi_idx, t} | ? | ? ← **the answer** |

### Concept 2: splits

To fill a row, try every way to **cut S into two parts** S1 | S2 that are already in the table, and keep the cheapest.

```
cost of a split = best[S1] + best[S2] + |S|
```

A split is valid only if both parts are connected and an edge links them.

**2 tables, {ct, mc}:** only one way, `ct ⋈ mc`, cost = 0 + 0 + 4,641 = **4,641**.

**3 tables, {ct, mc, t}:**

| Split | Valid? | Cost |
|---|---|---|
| {ct, mc} \| {t} | ✅ | 4,641 + 0 + 4,641 = **9,282** ← wins |
| {ct} \| {mc, t} | ✅ | 0 + 18,564 + 4,641 = 23,205 |
| {ct, t} \| {mc} | ❌ {ct, t} not connected | – |

**3 tables, {it, mi_idx, t}:**

| Split | Cost |
|---|---|
| {it, mi_idx} \| {t} | 12,213 + 0 + 12,213 = **24,426** ← wins |
| {it} \| {mi_idx, t} | 0 + 1,380,035 + 12,213 = 1,392,248 |

The winner is about 57 times cheaper. Filtering mi_idx through `it` first keeps the result small.

Note: |S| is the same for every split of S. Only the costs of the parts differ.

### Concept 3: fill order

When you cut a set in two, each part has **fewer tables** than the whole. So fill the table by size:

1. all 1-table rows
2. all 2-table rows
3. all 3-table rows
4. … up to all 5 tables

Each row only needs rows from earlier steps, so they are always ready. In the wrong order, good splits are skipped silently and DP returns a worse plan without any error.

### Concept 4: the answer

The last row (all 5 tables) holds the optimal plan. Each row stores its plan built from its parts' plans:

| S | cost | plan |
|---|---|---|
| {it, mi_idx} | 12,213 | `(it, mi_idx)` |
| {it, mc, mi_idx} | 12,654 | `((it, mi_idx), mc)` |
| {ct, it, mc, mi_idx} | 12,764 | `(ct, ((it, mi_idx), mc))` |
| **all 5** | **12,764 + 0 + 110 = 12,874** | `((ct, ((it, mi_idx), mc)), t)` |

Read the plan from the inside out: it ⋈ mi_idx, then ⋈ mc, then ⋈ ct, then ⋈ t.

DP compared all 5 splits of the full query, and this one was cheapest:

| Split | Cost |
|---|---|
| **{ct, it, mc, mi_idx} \| {t}** | **12,874** |
| {ct} \| {it, mc, mi_idx, t} | 13,205 |
| {ct, mc, t} \| {it, mi_idx} | 21,605 |
| {ct, mc, mi_idx, t} \| {it} | 21,839 |
| {ct, mc} \| {it, mi_idx, t} | 29,177 |

### DP summary

1. **Table:** one row per connected set, holding (cost, plan).
2. **Splits:** try every valid cut in two; keep the cheapest.
3. **Order:** small sets first.
4. **Answer:** the last row.

DP **fills every row**, all 19, by trying 32 valid splits.

---

## Part 2: A*

### Concept 1: the state

A state is **all the pieces you have so far**. A piece is a group of tables already joined (or a single table).

- **Start:** every table on its own, whatever the edges: `{ct} {it} {mc} {mi_idx} {t}`
- **Goal:** one piece with all tables: `{ct, it, mc, mi_idx, t}`
- **Each move joins two pieces into one**, so every move leaves one piece fewer.

**Rule for a move along edge a–b:** find the piece containing a and the piece containing b. If they are different pieces, merge them and keep the rest. If they are the same piece, skip the edge (already used).

**From the start state:** one move per edge, so 5 next states.

| Edge | Merge | Keep | Next state |
|---|---|---|---|
| ct–mc | {ct} + {mc} | {it} {mi_idx} {t} | {ct, mc} {it} {mi_idx} {t} |
| mc–t | {mc} + {t} | {ct} {it} {mi_idx} | {mc, t} {ct} {it} {mi_idx} |
| mc–mi_idx | {mc} + {mi_idx} | {ct} {it} {t} | {mc, mi_idx} {ct} {it} {t} |
| t–mi_idx | {t} + {mi_idx} | {ct} {it} {mc} | {mi_idx, t} {ct} {it} {mc} |
| it–mi_idx | {it} + {mi_idx} | {ct} {mc} {t} | {it, mi_idx} {ct} {mc} {t} |

A move can merge **any** two pieces, not only the newest. That is how bushy plans arise.

### Concept 2: g, the cost so far

```
g(start) = 0
g(new state) = g(old state) + cost of the move (rows of the new piece)
```

| State | Move | Cost of move | g |
|---|---|---|---|
| {ct} {it} {mc} {mi_idx} {t} | – | – | 0 |
| {ct, mc} {it} {mi_idx} {t} | ct–mc | 4,641 | 4,641 |
| {ct, mc, t} {it} {mi_idx} | mc–t | 4,641 | 9,282 |

The last join (the one that creates the goal) costs 0. This is Def. 4 in the paper. It does not change which plan wins, because every plan has the same final result. Report the full C_out (Def. 2) at the end.

### Concept 3: the open list

The **open list** holds states waiting to be explored. **Always take out the state with the smallest g.** (Strictly f = g + h; with h_zero, f = g.)

Two different actions:
- **Create:** add a next state to the open list (cheap).
- **Expand:** take a state out and create *its* next states (the real work).

After expanding the start:

| State | g |
|---|---|
| {ct, mc} {it} {mi_idx} {t} | 4,641 ← taken out next |
| {it, mi_idx} {ct} {mc} {t} | 12,213 |
| {mc, t} {ct} {it} {mi_idx} | 18,564 |
| {mc, mi_idx} {ct} {it} {t} | 49,788 |
| {mi_idx, t} {ct} {it} {mc} | 1,380,035 |

Expanding `{ct, mc} {it} {mi_idx} {t}` adds 4 states (ct–mc is skipped: same piece):

| Edge | Next state | g |
|---|---|---|
| mc–t | {ct, mc, t} {it} {mi_idx} | 4,641 + 4,641 = 9,282 |
| it–mi_idx | {it, mi_idx} {ct, mc} {t} | 4,641 + 12,213 = 16,854 |
| mc–mi_idx | {ct, mc, mi_idx} {it} {t} | 4,641 + 12,447 = 17,088 |
| t–mi_idx | {mi_idx, t} {ct, mc} {it} | 4,641 + 1,380,035 = 1,384,676 |

Then A* compares the **whole** open list again: new states and old ones waiting from earlier. The smallest is 9,282.

**If a path gets expensive, A\* jumps back** to an older, cheaper state. It does not commit to one path. A greedy method would, and that is why greedy methods can miss the optimal plan.

### Concept 4: when A* stops

```
1. Put the start state in the open list (g = 0)
2. Take out the state with the smallest g
3. If it is the goal → stop: this is the optimal plan
4. Otherwise expand it: create its next states, add them to the open list
5. Go back to 2
```

Stop when a goal is **taken out**, not when it is first created. Everything still waiting has g at least as big, and moves only add cost, so nothing can lead to a cheaper goal.

Example: the open list has a goal at g = 12,764 and a non-goal at g = 12,654. A* takes out the non-goal first and does **not** stop yet.

### Concept 5: duplicates

Different paths can reach the same state:

| Path to {ct, mc} {it, mi_idx} {t} | g |
|---|---|
| ct–mc, then it–mi_idx | 4,641 + 12,213 = 16,854 |
| it–mi_idx, then ct–mc | 12,213 + 4,641 = 16,854 |

Keep `best_g[state]`, the smallest g seen for each state:

| When a next state is created and it is… | Do |
|---|---|
| new | add it |
| seen before, and the new g is **smaller** | update `best_g`, add it again |
| seen before, and the new g is the same or bigger | skip it |

The old, more expensive copy stays in the open list (a heap cannot remove from the middle). When it is taken out later, skip it if its g > `best_g[state]`.

**Ties:** if two states have the same g, either can go first. Both lead to plans with the same cost. In code, use `(g, counter, state)` in the heap so ties are broken by insertion order.

### The full A* run on 1a (real trace)

| Step | Take out (smallest g) | g | What happens |
|---|---|---|---|
| 1 | {ct} {it} {mc} {mi_idx} {t} | 0 | start: create 5 next states |
| 2 | {ct, mc} {it} {mi_idx} {t} | 4,641 | create 4 next states (smallest new: 9,282) |
| 3 | {ct, mc, t} {it} {mi_idx} | 9,282 | its next states cost 21,495 and 21,729, so this path is now expensive |
| 4 | {it, mi_idx} {ct} {mc} {t} | 12,213 | **jumps back** to a state waiting since step 1. Adding mc costs only 441 → 12,654 |
| 5 | {it, mc, mi_idx} {ct} {t} | 12,654 | adding ct costs 110 → 12,764 |
| 6 | {ct, it, mc, mi_idx} {t} | 12,764 | adding t is the last join, free → goal at 12,764 |
| 7 | {ct, it, mc, mi_idx, t} | 12,764 | **goal taken out: stop** |

Plan: `(ct ⋈ (mc ⋈ (it ⋈ mi_idx))) ⋈ t`, C_out = 12,764 + 110 = **12,874**. This is the same cost as DP. (`mc ⋈ (it ⋈ mi_idx)` and `(it ⋈ mi_idx) ⋈ mc` are the same join with the two inputs swapped.)

A* expanded **7 states**, created 18, and never expanded the expensive ones (for example the 1,380,035 state).

### A* summary

1. **State:** all the pieces so far. Start = every table alone; goal = one piece.
2. **g:** the cost so far; each move adds the rows of the new piece.
3. **Open list:** always take out the smallest g, from the whole list.
4. **Stop:** when the state taken out is the goal.
5. **Duplicates:** keep the best g per state; skip worse or outdated copies.

---

## Part 3: DP vs A* side by side

| | DP | A* |
|---|---|---|
| Unit of work | a row: one set of tables | a state: all pieces so far |
| Order | by size: all pairs, then all triples, … | cheapest state first, any size |
| What it visits | **every** connected set | only states cheaper than the answer (often fewer) |
| Can skip expensive parts? | No | Yes: the 1,380,035 state was never expanded |
| Result on 1a | 12,874 | 12,874 (same cost; ties can give a different plan) |
| Role in the project | reference (correct answer) | the method to extend with the uncertainty-aware cost |

**Same cost rule, same answer, different order of work.** Both are optimal only **for the cardinalities they are given**. With PostgreSQL estimates, "optimal" may not be optimal for the true counts. That gap is RQ1.
