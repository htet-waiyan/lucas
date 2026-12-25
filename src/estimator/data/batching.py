"""Step 2: group queries into batches of padded arrays with masks.

Queries have different numbers of tables, joins and predicates. A batch
needs rectangular arrays, so each set is padded with zero rows up to the
longest set of that kind in the batch. The mask says which rows are real:

    query A has 2 tables, query B has 4  ->  pad A to 4 rows
    table_mask = [[1, 1, 0, 0],
                  [1, 1, 1, 1]]

The model uses the mask for the masked average:
    sum(MLP(row) * mask) / sum(mask)
so padding rows do not change the result.

Empty sets (e.g. a one-table query has no joins): we add one zero row WITH
mask 1, as the MSCN code does. Then sum(mask) is never 0, so the average
never divides by zero. The model sees "one all-zero join" for "no joins".

Arrays are numpy (float32). In PyTorch use torch.from_numpy(...).
Shapes: tables (B, T, table_dim), table_mask (B, T, 1), and the same for
joins and preds. The extra 1 in the mask shape lets it broadcast over the
hidden units in the model.

Usage (quick look at one batch):
    python -m src.estimator.data.batching
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

import numpy as np

from src.estimator.data.dataset import QueryDataset
from src.estimator.features.featurize import Features


@dataclass
class Batch:
    tables: np.ndarray       # (B, T, table_dim)
    table_mask: np.ndarray   # (B, T, 1)
    joins: np.ndarray        # (B, J, join_dim)
    join_mask: np.ndarray    # (B, J, 1)
    preds: np.ndarray        # (B, P, pred_dim)
    pred_mask: np.ndarray    # (B, P, 1)
    y: np.ndarray            # (B,) scaled labels in [0, 1]
    idx: np.ndarray          # (B,) query positions in the dataset


def pad_and_mask(sets: list[np.ndarray], dim: int) -> tuple[np.ndarray, np.ndarray]:
    """List of (n_i, dim) arrays -> padded (B, max_n, dim) and mask (B, max_n, 1)."""
    max_n = max(1, max(len(s) for s in sets))
    out = np.zeros((len(sets), max_n, dim), dtype=np.float32)
    mask = np.zeros((len(sets), max_n, 1), dtype=np.float32)
    for b, s in enumerate(sets):
        if len(s) == 0:
            mask[b, 0] = 1.0          # one zero row that counts (see module doc)
        else:
            out[b, :len(s)] = s
            mask[b, :len(s)] = 1.0
    return out, mask


def collate(feats: list[Features], y: np.ndarray, idx: np.ndarray,
            dims: tuple[int, int, int]) -> Batch:
    """Features of several queries -> one Batch."""
    t, tm = pad_and_mask([f.tables for f in feats], dims[0])
    j, jm = pad_and_mask([f.joins for f in feats], dims[1])
    p, pm = pad_and_mask([f.predicates for f in feats], dims[2])
    return Batch(t, tm, j, jm, p, pm, np.asarray(y, dtype=np.float32), np.asarray(idx))


def batches(ds: QueryDataset, indices: np.ndarray, batch_size: int = 1024,
            shuffle: bool = False, seed: int | None = None) -> Iterator[Batch]:
    """Yield batches over the given query positions (e.g. ds.train_idx).

    shuffle=True for training (new order each epoch: pass a different seed,
    or None for random). shuffle=False for validation and testing.
    """
    order = np.array(indices)
    if shuffle:
        np.random.default_rng(seed).shuffle(order)
    dims = (ds.table_dim, ds.join_dim, ds.pred_dim)
    for start in range(0, len(order), batch_size):
        idx = order[start:start + batch_size]
        yield collate([ds.features(i) for i in idx], ds.y[idx], idx, dims)


if __name__ == "__main__":
    ds = QueryDataset()
    b = next(batches(ds, ds.train_idx, batch_size=4, shuffle=True, seed=0))
    for name in ("tables", "joins", "preds"):
        arr = getattr(b, name)
        mask = getattr(b, name[:-1] + "_mask")     # table_mask, join_mask, pred_mask
        print(f"{name:7} {arr.shape}  mask per query: {mask[:, :, 0].astype(int).tolist()}")
    print(f"y   {b.y.round(3).tolist()}")
    print(f"ids {ds.ids[b.idx].tolist()}")
