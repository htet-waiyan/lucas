"""Turn a query (or a sub-query) into MSCN's three input sets.

  tables:     one row per table alias   [table one-hot (21) | bitmap (1000)]
  joins:      one row per join          [join edge one-hot (53)]
  predicates: one row per filter        [column one-hot (23) | operator one-hot (12) | value (1)]

All positions come from feature_spec.json (build it once with `spec`), so
training and test always use the same order.

Predicate rules:
  - value: numbers (int columns) scaled to [0, 1] with the column's min/max
    from the database; text and no-value filters (IS NULL, IN, OR) get 0.
    The table's bitmap carries the information for those.
  - BETWEEN lo AND hi is split into two rows: >= lo and <= hi.
  - (a OR b) on one column is one row with operator OR.

A set can be empty (e.g. no joins for one table); it then has 0 rows. The
model's batching step adds the zero row and mask.

Usage:
    python -m src.estimator.features.featurize spec data/synthetic_query/feature_spec.json
    python -m src.estimator.features.featurize show data/join_order_benchmark/1a.sql
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sqlglot
from sqlglot import exp

from src.estimator.features.bitmaps import N_SAMPLES, query_bitmaps, sample_sizes
from src.estimator.data.join_graph import Edge, build_join_graph
from src.core.query_graph import QueryGraph, parse_file
from src.estimator.data.value_pools import job_filter_columns

from src.paths import JOB_DIR, SYNTH_DIR

SPEC_PATH = SYNTH_DIR / "feature_spec.json"

OPERATORS = ["=", "!=", "<", "<=", ">", ">=", "IN",
             "LIKE", "NOT LIKE", "IS NULL", "IS NOT NULL", "OR"]
_CMP = {exp.EQ: "=", exp.NEQ: "!=", exp.LT: "<", exp.LTE: "<=",
        exp.GT: ">", exp.GTE: ">="}


# ---------------------------------------------------------------- spec

def build_spec(conn) -> dict:
    """Fixed positions for tables, joins, columns and operators, plus int ranges."""
    graph = build_join_graph(JOB_DIR)
    columns = [f"{t}.{c}" for t, cs in job_filter_columns(JOB_DIR).items() for c in cs]
    ranges = {}
    for tc in columns:
        t, c = tc.split(".")
        dtype = conn.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s AND column_name = %s",
            (t, c)).fetchone()[0]
        if dtype in ("integer", "bigint", "smallint"):
            lo, hi = conn.execute(f"SELECT min({c}), max({c}) FROM {t}").fetchone()
            ranges[tc] = [lo, hi]
    return {
        "tables": graph["tables"],
        "joins": [Edge(e["table_a"], e["col_a"], e["table_b"], e["col_b"]).sql()
                  for e in graph["edges"]],
        "columns": columns,
        "operators": OPERATORS,
        "int_ranges": ranges,
        "n_samples": N_SAMPLES,
    }


def load_spec(path: Path = SPEC_PATH) -> "Spec":
    return Spec(json.loads(Path(path).read_text()))


class Spec:
    """Lookup tables built from feature_spec.json."""

    def __init__(self, d: dict):
        self.d = d
        self.table_idx = {t: i for i, t in enumerate(d["tables"])}
        self.join_idx = {j: i for i, j in enumerate(d["joins"])}
        self.col_idx = {c: i for i, c in enumerate(d["columns"])}
        self.op_idx = {o: i for i, o in enumerate(d["operators"])}
        self.int_ranges = d["int_ranges"]
        self.n_samples = d["n_samples"]

    @property
    def table_dim(self) -> int:
        return len(self.table_idx) + self.n_samples

    @property
    def join_dim(self) -> int:
        return len(self.join_idx)

    @property
    def pred_dim(self) -> int:
        return len(self.col_idx) + len(self.op_idx) + 1


# ---------------------------------------------------------------- predicates

@dataclass
class Pred:
    column: str          # "table.column"
    op: str              # one of OPERATORS
    value: float         # in [0, 1], or 0 for text / no value


def _literal(e: exp.Expression):
    if isinstance(e, exp.Neg):                       # e.g. -1
        return -_literal(e.this)
    if isinstance(e, exp.Literal):
        return float(e.this) if not e.is_string else e.this
    raise ValueError(f"not a literal: {e.sql()}")


def parse_filter(sql: str, alias_table: dict[str, str], spec: Spec) -> list[Pred]:
    """One filter (SQL text, as in QueryGraph.filters) -> 1 or 2 Pred rows."""
    e = sqlglot.parse_one(sql, read="postgres")
    while isinstance(e, exp.Paren):
        e = e.this
    col = e.find(exp.Column)
    column = f"{alias_table[col.table]}.{col.name}"
    if column not in spec.col_idx:
        raise ValueError(f"column {column} not in feature spec: {sql}")
    rng = spec.int_ranges.get(column)

    def scale(v) -> float:
        if rng is None or isinstance(v, str):
            return 0.0
        lo, hi = rng
        return min(1.0, max(0.0, (float(v) - lo) / (hi - lo))) if hi > lo else 0.0

    if isinstance(e, exp.Or):
        return [Pred(column, "OR", 0.0)]
    if isinstance(e, exp.Between):
        return [Pred(column, ">=", scale(_literal(e.args["low"]))),
                Pred(column, "<=", scale(_literal(e.args["high"])))]
    if isinstance(e, exp.In):
        return [Pred(column, "IN", 0.0)]
    if isinstance(e, exp.Like):
        return [Pred(column, "NOT LIKE" if e.args.get("negate") else "LIKE", 0.0)]
    if isinstance(e, exp.Is):
        return [Pred(column, "IS NOT NULL" if e.args.get("negate") else "IS NULL", 0.0)]
    if type(e) in _CMP:
        return [Pred(column, _CMP[type(e)], scale(_literal(e.expression)))]
    raise ValueError(f"unsupported filter: {sql}")


# ---------------------------------------------------------------- vectors

@dataclass
class Features:
    tables: np.ndarray       # (n_tables, table_dim)
    joins: np.ndarray        # (n_joins, join_dim)
    predicates: np.ndarray   # (n_preds, pred_dim)


def featurize(g: QueryGraph, bitmaps: dict[str, list[int]], spec: Spec,
              aliases: frozenset[str] | None = None) -> Features:
    """Vectors for the whole query, or for the sub-query over `aliases`.

    bitmaps: {alias: bitmap} from src.estimator.features.bitmaps.query_bitmaps (compute once per
    query, then reuse for all its sub-queries).
    """
    aliases = frozenset(g.relations) if aliases is None else frozenset(aliases)
    order = sorted(aliases)
    n_tab = len(spec.table_idx)

    tables = np.zeros((len(order), spec.table_dim), dtype=np.float32)
    for r, a in enumerate(order):
        tables[r, spec.table_idx[g.relations[a]]] = 1.0
        tables[r, n_tab:] = bitmaps[a]

    joins_in = g.joins_within(aliases)
    joins = np.zeros((len(joins_in), spec.join_dim), dtype=np.float32)
    for r, j in enumerate(joins_in):
        e = Edge.make(g.relations[j.left_alias], j.left_col,
                      g.relations[j.right_alias], j.right_col)
        joins[r, spec.join_idx[e.sql()]] = 1.0

    preds = [p for a in order for f in g.filters.get(a, [])
             for p in parse_filter(f, g.relations, spec)]
    n_col, n_op = len(spec.col_idx), len(spec.op_idx)
    predicates = np.zeros((len(preds), spec.pred_dim), dtype=np.float32)
    for r, p in enumerate(preds):
        predicates[r, spec.col_idx[p.column]] = 1.0
        predicates[r, n_col + spec.op_idx[p.op]] = 1.0
        predicates[r, n_col + n_op] = p.value

    return Features(tables, joins, predicates)


# ---------------------------------------------------------------- CLI

def connect():
    import psycopg
    return psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("spec")
    s.add_argument("out", type=Path, nargs="?", default=SPEC_PATH)
    w = sub.add_parser("show")
    w.add_argument("sql_file", type=Path)
    args = ap.parse_args()

    with connect() as conn:
        if args.cmd == "spec":
            spec = build_spec(conn)
            args.out.write_text(json.dumps(spec, indent=1))
            print(f"{len(spec['tables'])} tables, {len(spec['joins'])} joins, "
                  f"{len(spec['columns'])} columns, {len(spec['operators'])} operators, "
                  f"int ranges {spec['int_ranges']} -> {args.out}")
        else:
            spec = load_spec()
            g = parse_file(args.sql_file)
            f = featurize(g, query_bitmaps(conn, g, sample_sizes(conn)), spec)
            print(f"tables     {f.tables.shape}")
            for row, a in zip(f.tables, sorted(g.relations)):
                t = spec.d["tables"][int(row[:len(spec.table_idx)].argmax())]
                print(f"  {a:8} -> {t:16} bitmap ones: {int(row[len(spec.table_idx):].sum())}")
            print(f"joins      {f.joins.shape}")
            for row in f.joins:
                print(f"  {spec.d['joins'][int(row.argmax())]}")
            print(f"predicates {f.predicates.shape}")
            nc, no = len(spec.col_idx), len(spec.op_idx)
            for row in f.predicates:
                print(f"  {spec.d['columns'][int(row[:nc].argmax())]:26} "
                      f"{spec.d['operators'][int(row[nc:nc + no].argmax())]:12} "
                      f"value={row[-1]:.3f}")
