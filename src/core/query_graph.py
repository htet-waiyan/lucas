"""Build a query graph from a JOB SQL query.

A query graph has:
  - relations: one node per table alias (alias -> table name)
  - filters:   predicates that use only one alias (alias -> list of SQL strings)
  - joins:     equality predicates between two aliases (the edges)
  - implied:   join predicates that follow from the written ones, e.g.
               a.x = b.y and c.z = b.y imply a.x = c.z (same column b.y).
               PostgreSQL derives these too ("equivalence classes"), so the
               graph must have them, or DP / A* search fewer plans than it does.

The search methods (DP, GOO, A*, GA/GP) only see this graph plus a
cardinality function. They never see SQL.

Usage:
    python -m src.core.query_graph data/join_order_benchmark/1a.sql
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp


@dataclass(frozen=True)
class JoinPredicate:
    """One equality join condition: left_alias.left_col = right_alias.right_col."""

    left_alias: str
    left_col: str
    right_alias: str
    right_col: str

    def sql(self) -> str:
        return f"{self.left_alias}.{self.left_col} = {self.right_alias}.{self.right_col}"


@dataclass
class QueryGraph:
    name: str
    relations: dict[str, str]                                  # alias -> table
    filters: dict[str, list[str]] = field(default_factory=dict)  # alias -> predicates
    joins: list[JoinPredicate] = field(default_factory=list)
    implied: list[JoinPredicate] = field(default_factory=list)

    # ---- graph helpers -------------------------------------------------

    def all_joins(self) -> list[JoinPredicate]:
        """Written joins, then implied joins."""
        return self.joins + self.implied

    def add_implied_joins(self) -> None:
        """Fill `implied`: every equality that follows from the written joins.

        Columns linked by '=' form a group (an equivalence class). Any two
        columns of one group on different aliases are equal, so they give a
        join predicate. Only pairs not already written are added.
        """
        parent: dict[tuple[str, str], tuple[str, str]] = {}

        def find(c):
            parent.setdefault(c, c)
            while parent[c] != c:
                c = parent[c]
            return c

        for j in self.joins:
            parent[find((j.left_alias, j.left_col))] = find((j.right_alias, j.right_col))
        groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for c in sorted(parent):
            groups.setdefault(find(c), []).append(c)

        written = {frozenset([(j.left_alias, j.left_col), (j.right_alias, j.right_col)])
                   for j in self.joins}
        self.implied = []
        for cols in groups.values():
            for i, (a1, c1) in enumerate(cols):
                for a2, c2 in cols[i + 1:]:
                    if a1 != a2 and frozenset([(a1, c1), (a2, c2)]) not in written:
                        self.implied.append(JoinPredicate(a1, c1, a2, c2))

    def neighbours(self, alias: str) -> set[str]:
        """Aliases that share at least one (written or implied) join predicate with `alias`."""
        out = set()
        for j in self.all_joins():
            if j.left_alias == alias:
                out.add(j.right_alias)
            elif j.right_alias == alias:
                out.add(j.left_alias)
        return out

    def edges(self) -> set[frozenset[str]]:
        """Distinct join edges, written or implied (a pair may have several predicates)."""
        return {frozenset((j.left_alias, j.right_alias)) for j in self.all_joins()}

    def is_connected(self, aliases: frozenset[str]) -> bool:
        """True if the aliases form a connected subgraph (no cross product)."""
        if not aliases:
            return False
        start = next(iter(aliases))
        seen, stack = {start}, [start]
        while stack:
            for n in self.neighbours(stack.pop()) & aliases:
                if n not in seen:
                    seen.add(n)
                    stack.append(n)
        return seen == set(aliases)

    def connected_subsets(self, min_size: int = 1) -> list[frozenset[str]]:
        """All connected subsets of aliases, smallest first.

        These are the sub-plans that DP / A* need a cardinality for.
        """
        level = {frozenset([a]) for a in self.relations}
        result = set(level)
        while level:
            nxt = set()
            for s in level:
                for a in s:
                    for n in self.neighbours(a) - s:
                        nxt.add(s | {n})
            nxt -= result
            result |= nxt
            level = nxt
        return sorted((s for s in result if len(s) >= min_size),
                      key=lambda s: (len(s), sorted(s)))

    # ---- SQL for sub-plans ---------------------------------------------

    def subquery_sql(self, aliases: frozenset[str] | set[str],
                     select: str = "COUNT(*)") -> str:
        """SELECT <select> over only these aliases, their filters and the joins between them.

        Use select="COUNT(*)" for true cardinalities, and select="*" under
        EXPLAIN for estimates (so the top plan node is the join, not an aggregate).
        """
        aliases = frozenset(aliases)
        unknown = aliases - self.relations.keys()
        if unknown:
            raise ValueError(f"unknown aliases: {sorted(unknown)}")
        froms = ", ".join(f"{self.relations[a]} AS {a}" for a in sorted(aliases))
        preds = [p for a in sorted(aliases) for p in self.filters.get(a, [])]
        preds += [j.sql() for j in self.joins_within(aliases)]
        where = f" WHERE {' AND '.join(preds)}" if preds else ""
        return f"SELECT {select} FROM {froms}{where};"

    def joins_within(self, aliases: frozenset[str] | set[str]) -> list[JoinPredicate]:
        """The join predicates for a sub-query over these aliases.

        All written joins inside the set, plus only the implied joins that are
        needed: an implied join is added only if the written ones (inside the
        set) do not already make its two columns equal. Example in 32a: for
        {k, mk, ml}, t1 is missing, so mk.movie_id = ml.movie_id is added.
        With t1 in the set, it is not needed (it follows through t1.id).
        """
        aliases = frozenset(aliases)
        inside = [j for j in self.joins
                  if j.left_alias in aliases and j.right_alias in aliases]
        parent: dict[tuple[str, str], tuple[str, str]] = {}

        def find(c):
            parent.setdefault(c, c)
            while parent[c] != c:
                c = parent[c]
            return c

        for j in inside:
            parent[find((j.left_alias, j.left_col))] = find((j.right_alias, j.right_col))
        out = list(inside)
        for j in self.implied:
            if j.left_alias in aliases and j.right_alias in aliases:
                a, b = find((j.left_alias, j.left_col)), find((j.right_alias, j.right_col))
                if a != b:
                    parent[a] = b
                    out.append(j)
        return out

    def explain_sql(self, aliases: frozenset[str] | set[str]) -> str:
        """EXPLAIN for one sub-plan. Read "Plan Rows" of the top node for the estimate."""
        return "EXPLAIN (FORMAT JSON) " + self.subquery_sql(aliases, select="*")

    # ---- printing ------------------------------------------------------

    def summary(self) -> str:
        lines = [f"Query {self.name}: {len(self.relations)} relations, "
                 f"{len(self.edges())} edges ({len(self.joins)} join predicates, "
                 f"{len(self.implied)} implied)"]
        lines.append("Relations:")
        for a, t in sorted(self.relations.items()):
            lines.append(f"  {a:8} {t}")
        lines.append("Filters:")
        for a in sorted(self.filters):
            for p in self.filters[a]:
                lines.append(f"  {a:8} {p}")
        lines.append("Joins:")
        for j in self.joins:
            lines.append(f"  {j.sql()}")
        for j in self.implied:
            lines.append(f"  {j.sql()}   (implied)")
        return "\n".join(lines)


# ---- parsing -----------------------------------------------------------

def _conjuncts(e: exp.Expression):
    """Split a WHERE expression into its top-level AND parts."""
    while isinstance(e, exp.Paren) and isinstance(e.this, exp.And):
        e = e.this
    if isinstance(e, exp.And):
        yield from _conjuncts(e.left)
        yield from _conjuncts(e.right)
    else:
        yield e


def parse_query(sql: str, name: str = "query") -> QueryGraph:
    tree = sqlglot.parse_one(sql, read="postgres")

    relations: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        alias = t.alias_or_name
        if alias in relations:
            raise ValueError(f"{name}: duplicate alias {alias}")
        relations[alias] = t.name

    g = QueryGraph(name=name, relations=relations)
    where = tree.args.get("where")
    if where is None:
        return g

    for cond in _conjuncts(where.this):
        cols = list(cond.find_all(exp.Column))
        if any(not c.table for c in cols):
            raise ValueError(f"{name}: unqualified column in {cond.sql()}")
        aliases = {c.table for c in cols}
        if not aliases <= relations.keys():
            raise ValueError(f"{name}: unknown alias in {cond.sql()}")

        is_join = (isinstance(cond, exp.EQ)
                   and isinstance(cond.left, exp.Column)
                   and isinstance(cond.right, exp.Column)
                   and cond.left.table != cond.right.table)
        if is_join:
            g.joins.append(JoinPredicate(cond.left.table, cond.left.name,
                                         cond.right.table, cond.right.name))
        elif len(aliases) == 1:
            g.filters.setdefault(aliases.pop(), []).append(cond.sql(dialect="postgres"))
        else:
            raise ValueError(f"{name}: predicate is neither a filter nor an "
                             f"equi-join: {cond.sql()}")
    g.add_implied_joins()
    return g


def parse_file(path: str | Path) -> QueryGraph:
    path = Path(path)
    return parse_query(path.read_text(), name=path.stem)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        g = parse_file(p)
        print(g.summary())
        print(f"Connected: {g.is_connected(frozenset(g.relations))}")
        print(f"Connected subsets: {len(g.connected_subsets())}")
        print()
