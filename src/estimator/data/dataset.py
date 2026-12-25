"""Step 1: turn the labelled training queries into MSCN vectors, once.

Build reads train.jsonl ({"id", "sql", "count"} per line), featurises each
whole query (tables, joins, predicates; see src.estimator.features.featurize)
and saves everything to one .npz file:

  ids, counts            one entry per query
  tables, joins, preds   all rows of all queries, stacked ("flat")
  *_offsets              query i owns rows offsets[i] : offsets[i+1]
  train_idx, val_idx     a fixed random split (default 10% validation)
  log_min, log_max       label range, from the TRAINING part only

Why flat + offsets: each query has a different number of rows, so they do
not fit in one rectangular array. Padding happens later, per batch
(src.estimator.data.batching).

Labels: y = (log(count) - log_min) / (log_max - log_min), so y is in [0, 1]
on the training set. Counts of 0 are treated as 1 (log(0) is undefined;
the q-error also treats 0 as 1). The range comes only from the training
part, so the validation set does not leak into training.

Usage:
    python -m src.estimator.data.dataset build
    python -m src.estimator.data.dataset show
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src.core.query_graph import parse_query
from src.estimator.features.bitmaps import connect, query_bitmaps, sample_sizes
from src.estimator.features.featurize import Features, Spec, featurize, load_spec
from src.paths import SYNTH_DIR

TRAIN_PATH = SYNTH_DIR / "train.jsonl"
DATASET_PATH = SYNTH_DIR / "dataset.npz"


# ---------------------------------------------------------------- labels

@dataclass
class LabelScaler:
    """count <-> y in [0, 1], via log. Fitted on the training counts."""
    log_min: float
    log_max: float

    @classmethod
    def fit(cls, counts: np.ndarray) -> "LabelScaler":
        logs = np.log(np.maximum(counts, 1))
        return cls(float(logs.min()), float(logs.max()))

    def scale(self, counts: np.ndarray) -> np.ndarray:
        logs = np.log(np.maximum(counts, 1))
        return ((logs - self.log_min) / (self.log_max - self.log_min)).astype(np.float32)

    def unscale(self, y: np.ndarray) -> np.ndarray:
        """Model output -> estimated count. Use this before computing q-error."""
        return np.exp(np.asarray(y) * (self.log_max - self.log_min) + self.log_min)


# ---------------------------------------------------------------- split

def split(n: int, val_share: float = 0.1, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Random (train_idx, val_idx) over n queries, both sorted."""
    perm = np.random.default_rng(seed).permutation(n)
    n_val = int(round(n * val_share))
    return np.sort(perm[n_val:]), np.sort(perm[:n_val])


# ---------------------------------------------------------------- build

def _stack(parts: list[np.ndarray], dim: int, dtype) -> tuple[np.ndarray, np.ndarray]:
    """List of (n_i, dim) arrays -> one (sum n_i, dim) array + offsets (len+1)."""
    offsets = np.zeros(len(parts) + 1, dtype=np.int64)
    offsets[1:] = np.cumsum([len(p) for p in parts])
    flat = np.concatenate(parts).astype(dtype) if offsets[-1] else np.zeros((0, dim), dtype)
    return flat, offsets


def build(train_path: Path = TRAIN_PATH, out_path: Path = DATASET_PATH,
          val_share: float = 0.1, seed: int = 0) -> None:
    spec = load_spec()
    rows = [json.loads(line) for line in train_path.open() if line.strip()]
    ids, counts, feats, skipped = [], [], [], []

    t0 = time.time()
    with connect() as conn:
        sizes = sample_sizes(conn)
        for i, r in enumerate(rows, 1):
            try:
                g = parse_query(r["sql"], name=r["id"])
                f = featurize(g, query_bitmaps(conn, g, sizes), spec)
            except ValueError as e:
                skipped.append((r["id"], str(e)[:100]))
                continue
            ids.append(r["id"])
            counts.append(r["count"])
            feats.append(f)
            if i % 1000 == 0:
                print(f"{i}/{len(rows)} featurised, {time.time() - t0:.0f} s", flush=True)

    # one-hots and bitmaps are 0/1, so uint8 is exact and 4x smaller than float32
    tables, t_off = _stack([f.tables for f in feats], spec.table_dim, np.uint8)
    joins, j_off = _stack([f.joins for f in feats], spec.join_dim, np.uint8)
    preds, p_off = _stack([f.predicates for f in feats], spec.pred_dim, np.float32)

    counts = np.array(counts, dtype=np.int64)
    train_idx, val_idx = split(len(ids), val_share, seed)
    scaler = LabelScaler.fit(counts[train_idx])

    np.savez_compressed(
        out_path, ids=np.array(ids), counts=counts,
        tables=tables, tables_offsets=t_off,
        joins=joins, joins_offsets=j_off,
        preds=preds, preds_offsets=p_off,
        train_idx=train_idx, val_idx=val_idx,
        log_min=scaler.log_min, log_max=scaler.log_max,
        val_share=val_share, seed=seed)
    print(f"{len(ids)} queries saved to {out_path} "
          f"({len(train_idx)} train, {len(val_idx)} val), {len(skipped)} skipped")
    for qid, msg in skipped[:10]:
        print(f"  skipped {qid}: {msg}")


# ---------------------------------------------------------------- load

class QueryDataset:
    """The saved dataset. ds[i] -> (Features, y) for query i."""

    def __init__(self, path: Path = DATASET_PATH):
        z = np.load(path)
        self.ids = z["ids"]
        self.counts = z["counts"]
        self.train_idx = z["train_idx"]
        self.val_idx = z["val_idx"]
        self.scaler = LabelScaler(float(z["log_min"]), float(z["log_max"]))
        self.y = self.scaler.scale(self.counts)   # val y can fall slightly outside [0, 1]
        self._tables, self._t_off = z["tables"], z["tables_offsets"]
        self._joins, self._j_off = z["joins"], z["joins_offsets"]
        self._preds, self._p_off = z["preds"], z["preds_offsets"]
        self.table_dim = self._tables.shape[1]
        self.join_dim = self._joins.shape[1]
        self.pred_dim = self._preds.shape[1]

    def __len__(self) -> int:
        return len(self.ids)

    def features(self, i: int) -> Features:
        return Features(
            self._tables[self._t_off[i]:self._t_off[i + 1]].astype(np.float32),
            self._joins[self._j_off[i]:self._j_off[i + 1]].astype(np.float32),
            self._preds[self._p_off[i]:self._p_off[i + 1]])

    def __getitem__(self, i: int) -> tuple[Features, float]:
        return self.features(i), float(self.y[i])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--train", type=Path, default=TRAIN_PATH)
    b.add_argument("--out", type=Path, default=DATASET_PATH)
    b.add_argument("--val-share", type=float, default=0.1)
    b.add_argument("--seed", type=int, default=0)
    s = sub.add_parser("show")
    s.add_argument("path", type=Path, nargs="?", default=DATASET_PATH)
    args = ap.parse_args()

    if args.cmd == "build":
        build(args.train, args.out, args.val_share, args.seed)
    else:
        ds = QueryDataset(args.path)
        n_t = np.diff(ds._t_off); n_j = np.diff(ds._j_off); n_p = np.diff(ds._p_off)
        print(f"{len(ds)} queries: {len(ds.train_idx)} train, {len(ds.val_idx)} val")
        print(f"dims: table {ds.table_dim}, join {ds.join_dim}, pred {ds.pred_dim}")
        print(f"rows per query (min/mean/max): tables {n_t.min()}/{n_t.mean():.1f}/{n_t.max()}, "
              f"joins {n_j.min()}/{n_j.mean():.1f}/{n_j.max()}, "
              f"preds {n_p.min()}/{n_p.mean():.1f}/{n_p.max()}")
        print(f"log count range (train): {ds.scaler.log_min:.2f} .. {ds.scaler.log_max:.2f}")
        print(f"y range: train {ds.y[ds.train_idx].min():.3f}..{ds.y[ds.train_idx].max():.3f}, "
              f"val {ds.y[ds.val_idx].min():.3f}..{ds.y[ds.val_idx].max():.3f}")
