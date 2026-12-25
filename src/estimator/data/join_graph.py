"""Build the schema join graph from the JOB queries.

The IMDb schema has no foreign keys declared, so we learn which tables can
join from the JOB queries themselves: the union of all their join predicates,
at table level (aliases replaced by table names).

Each edge is one join condition, e.g. title.id = movie_companies.movie_id.
  - queries: how many JOB queries use it
  - written: True if some query writes it; False if it is only implied
             (follows from other joins, e.g. mc.movie_id = mk.movie_id)

The synthetic query generator walks this graph to pick connected tables.

Usage:
    python -m src.estimator.data.join_graph data/join_order_benchmark data/synthetic_query/join_graph.json
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from src.core.query_graph import parse_file

NON_QUERY_FILES = {"schema", "fkindexes"}


@dataclass(frozen=True)
class Edge:
    """One join condition between two tables, stored in a fixed order."""

    table_a: str
    col_a: str
    table_b: str
    col_b: str

    @staticmethod
    def make(t1: str, c1: str, t2: str, c2: str) -> "Edge":
        (ta, ca), (tb, cb) = sorted([(t1, c1), (t2, c2)])
        return Edge(ta, ca, tb, cb)

    def sql(self) -> str:
        return f"{self.table_a}.{self.col_a} = {self.table_b}.{self.col_b}"


def query_files(job_dir: str | Path) -> list[Path]:
    return sorted(p for p in Path(job_dir).glob("*.sql") if p.stem not in NON_QUERY_FILES)


def build_join_graph(job_dir: str | Path) -> dict:
    """Return {"tables": [...], "edges": [{...}, ...]} from all JOB queries."""
    uses: dict[Edge, set[str]] = {}
    written: set[Edge] = set()
    tables: set[str] = set()

    for path in query_files(job_dir):
        g = parse_file(path)
        tables |= set(g.relations.values())
        for j in g.all_joins():
            t1, t2 = g.relations[j.left_alias], g.relations[j.right_alias]
            if t1 == t2:
                continue  # self-join (e.g. title t1, title t2): not a schema edge
            e = Edge.make(t1, j.left_col, t2, j.right_col)
            uses.setdefault(e, set()).add(g.name)
            if j in g.joins:
                written.add(e)

    edges = [
        {"table_a": e.table_a, "col_a": e.col_a,
         "table_b": e.table_b, "col_b": e.col_b,
         "queries": len(q), "written": e in written}
        for e, q in sorted(uses.items(), key=lambda kv: (kv[0].table_a, kv[0].table_b,
                                                         kv[0].col_a, kv[0].col_b))
    ]
    return {"tables": sorted(tables), "edges": edges}


def neighbours(graph: dict, table: str, written_only: bool = False) -> set[str]:
    """Tables that can join with `table`."""
    out = set()
    for e in graph["edges"]:
        if written_only and not e["written"]:
            continue
        if e["table_a"] == table:
            out.add(e["table_b"])
        elif e["table_b"] == table:
            out.add(e["table_a"])
    return out


def summary(graph: dict) -> str:
    n_written = sum(e["written"] for e in graph["edges"])
    lines = [f"{len(graph['tables'])} tables, {len(graph['edges'])} edges "
             f"({n_written} written, {len(graph['edges']) - n_written} implied only)"]
    for e in graph["edges"]:
        tag = "" if e["written"] else "   (implied)"
        lines.append(f"  {e['queries']:3}  {e['table_a']}.{e['col_a']} = "
                     f"{e['table_b']}.{e['col_b']}{tag}")
    return "\n".join(lines)


if __name__ == "__main__":
    from src.paths import JOB_DIR
    job_dir = sys.argv[1] if len(sys.argv) > 1 else JOB_DIR
    graph = build_join_graph(job_dir)
    print(summary(graph))
    if len(sys.argv) > 2:
        out = Path(sys.argv[2])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(graph, indent=2))
        print(f"\nSaved to {out}")
