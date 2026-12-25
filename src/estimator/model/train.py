"""Step 4: train MSCN with q-error loss and early stopping.

Loss (as in the MSCN paper): mean q-error over the batch.
    q = max(est / true, true / est),  est and true are row counts.
Both counts come from unscaling: count = exp(y * R + log_min), R = log_max - log_min.
So est / true = exp((y_hat - y) * R), and the q-error is simply
    q = exp(|y_hat - y| * R)
We compute it in this form: same value, no huge counts on the way.

--loss logq (the default) uses log(q) = |y_hat - y| * R instead. Its
gradients do not blow up when the model is very wrong. On our data it gave
a validation median q-error of 3.9, compared with about 20 for --loss q
(25 Dec 2026).

Early stopping: after each epoch, compute the SAME loss on the validation
set (val_loss). Keep the best model so far. Stop when it has not improved
for --patience epochs. (Not the mean q-error: a few huge errors make it jump
around, so it picks a bad epoch, especially with --loss logq.)

Output (in models/):
    <name>.pt         best model weights + settings + label range
    <name>_log.csv    one row per epoch: train loss, val q-error stats

Usage:
    python -m src.estimator.model.train --name mscn_seed0 --seed 0
    python -m src.estimator.model.train --name quick --epochs 3
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import numpy as np
import torch

from src.estimator.data.batching import batches
from src.estimator.data.dataset import DATASET_PATH, LabelScaler, QueryDataset
from src.estimator.model.mscn import MSCN, to_tensors
from src.paths import MODELS_DIR


def q_error_loss(y_hat: torch.Tensor, y: torch.Tensor, log_range: float,
                 kind: str = "q") -> torch.Tensor:
    """Mean q-error (kind="q") or mean log q-error (kind="logq") of a batch."""
    log_q = (y_hat - y).abs() * log_range
    return (log_q.exp() if kind == "q" else log_q).mean()


@torch.no_grad()
def predict(model: MSCN, ds: QueryDataset, indices: np.ndarray,
            batch_size: int = 2048, device: str = "cpu") -> np.ndarray:
    """Scaled predictions y_hat for the given queries, in the same order."""
    model.eval()
    out = [model(*to_tensors(b, device)).cpu().numpy()
           for b in batches(ds, indices, batch_size, shuffle=False)]
    return np.concatenate(out)


def q_errors(est: np.ndarray, true: np.ndarray) -> np.ndarray:
    """q-error per query from counts (0 treated as 1, as in the labels)."""
    est, true = np.maximum(est, 1), np.maximum(true, 1)
    return np.maximum(est / true, true / est)


def summary(q: np.ndarray) -> dict[str, float]:
    return {"median": float(np.median(q)), "p90": float(np.percentile(q, 90)),
            "p95": float(np.percentile(q, 95)), "p99": float(np.percentile(q, 99)),
            "max": float(q.max()), "mean": float(q.mean())}


def train(name: str, seed: int = 0, epochs: int = 200, patience: int = 20,
          batch_size: int = 1024, lr: float = 1e-3, hidden: int = 256,
          loss_kind: str = "logq", device: str = "cpu",
          dataset_path: Path = DATASET_PATH) -> Path:
    torch.manual_seed(seed)                     # different seed -> different start weights
    ds = QueryDataset(dataset_path)
    log_range = ds.scaler.log_max - ds.scaler.log_min
    model = MSCN(ds.table_dim, ds.join_dim, ds.pred_dim, hidden).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    ckpt_path = MODELS_DIR / f"{name}.pt"
    log_path = MODELS_DIR / f"{name}_log.csv"
    val_true = ds.counts[ds.val_idx]
    best, best_epoch = float("inf"), 0
    settings = dict(seed=seed, batch_size=batch_size, lr=lr, hidden=hidden,
                    loss=loss_kind, dataset=str(dataset_path))

    with log_path.open("w", newline="") as f:
        log = csv.writer(f)
        log.writerow(["epoch", "train_loss", "val_loss", "val_median", "val_p95", "val_max",
                      "val_mean", "seconds"])
        for epoch in range(1, epochs + 1):
            t0 = time.time()
            model.train()
            total, n = 0.0, 0
            # new shuffle each epoch, but repeatable for a given seed
            for b in batches(ds, ds.train_idx, batch_size, shuffle=True,
                             seed=seed * 100_000 + epoch):
                y = torch.from_numpy(b.y).to(device)
                loss = q_error_loss(model(*to_tensors(b, device)), y, log_range, loss_kind)
                opt.zero_grad()
                loss.backward()
                opt.step()
                total += loss.item() * len(y)
                n += len(y)

            y_hat = predict(model, ds, ds.val_idx, device=device)
            val_loss = q_error_loss(torch.from_numpy(y_hat), torch.from_numpy(ds.y[ds.val_idx]),
                                    log_range, loss_kind).item()
            s = summary(q_errors(ds.scaler.unscale(y_hat), val_true))
            secs = time.time() - t0
            log.writerow([epoch, total / n, val_loss, s["median"], s["p95"], s["max"], s["mean"],
                          round(secs, 2)])
            f.flush()

            improved = val_loss < best
            if improved:
                best, best_epoch = val_loss, epoch
                torch.save({"state_dict": model.state_dict(),
                            "dims": (ds.table_dim, ds.join_dim, ds.pred_dim),
                            "log_min": ds.scaler.log_min, "log_max": ds.scaler.log_max,
                            "epoch": epoch, "val_loss": val_loss, "val": s,
                            "settings": settings}, ckpt_path)
            print(f"epoch {epoch:3}  train {total / n:10.2f}  val {val_loss:10.2f}  median {s['median']:6.2f}"
                  f"  p95 {s['p95']:8.2f}  mean {s['mean']:8.2f}  {secs:.1f}s"
                  f"{'  *' if improved else ''}", flush=True)
            if epoch - best_epoch >= patience:
                print(f"no improvement for {patience} epochs, stopping")
                break

    print(f"best epoch {best_epoch}, val loss ({loss_kind}) {best:.3f} -> {ckpt_path}")
    return ckpt_path


def load_model(path: Path, device: str = "cpu") -> tuple[MSCN, LabelScaler]:
    """Trained model (in eval mode) and its label scaler, from a .pt file."""
    ck = torch.load(path, map_location=device)
    model = MSCN(*ck["dims"], hidden=ck["settings"]["hidden"]).to(device)
    model.load_state_dict(ck["state_dict"])
    model.eval()
    return model, LabelScaler(ck["log_min"], ck["log_max"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="mscn_seed0")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--epochs", type=int, default=200)
    ap.add_argument("--patience", type=int, default=20)
    ap.add_argument("--batch-size", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--loss", choices=["q", "logq"], default="logq")
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()
    train(args.name, args.seed, args.epochs, args.patience, args.batch_size,
          args.lr, args.hidden, args.loss, args.device)
