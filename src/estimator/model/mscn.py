"""MSCN model (Kipf et al. 2019): three set modules + one output MLP."""

from __future__ import annotations

import torch
from torch import nn


class SetMLP(nn.Module):
    """One set module: the same MLP on every row, then a masked average.

    x:    (B, n, in_dim)   padded rows of one set (tables, joins or predicates)
    mask: (B, n, 1)        1 = real row, 0 = padding
    out:  (B, hidden)      one vector per query
    """

    def __init__(self, in_dim: int, hidden: int = 256):
        super().__init__()
        self.mlp = nn.Sequential(
            nn.Linear(in_dim, hidden), nn.ReLU(),
            nn.Linear(hidden, hidden), nn.ReLU(),
        )

    def forward(self, x: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        h = self.mlp(x)                                  # (B, n, hidden), per row
        return (h * mask).sum(dim=1) / mask.sum(dim=1)   # (B, hidden), padding ignored


class MSCN(nn.Module):
    """Three set modules (tables, joins, predicates) -> concat -> MLP_m -> y in (0, 1).

    The output is a scaled log count (see LabelScaler in
    src.estimator.data.dataset). Unscale it to get a row count.
    """

    def __init__(self, table_dim: int, join_dim: int, pred_dim: int, hidden: int = 256):
        super().__init__()
        self.tables = SetMLP(table_dim, hidden)     # MLP_t
        self.joins = SetMLP(join_dim, hidden)       # MLP_j
        self.preds = SetMLP(pred_dim, hidden)       # MLP_p
        self.out = nn.Sequential(                   # MLP_m
            nn.Linear(3 * hidden, hidden), nn.ReLU(),
            nn.Linear(hidden, 1), nn.Sigmoid(),
        )

    def forward(self, tables, table_mask, joins, join_mask, preds, pred_mask) -> torch.Tensor:
        t = self.tables(tables, table_mask)          # (B, hidden)
        j = self.joins(joins, join_mask)             # (B, hidden)
        p = self.preds(preds, pred_mask)             # (B, hidden)
        x = torch.cat([t, j, p], dim=1)              # (B, 3 * hidden)
        return self.out(x).squeeze(1)                # (B,)


def to_tensors(batch, device: str | torch.device = "cpu") -> tuple[torch.Tensor, ...]:
    """Batch (numpy) -> the 6 model inputs as tensors on `device`.

    Usage: y_hat = model(*to_tensors(batch, device))
    """
    arrays = (batch.tables, batch.table_mask, batch.joins, batch.join_mask,
              batch.preds, batch.pred_mask)
    return tuple(torch.from_numpy(a).to(device) for a in arrays)
