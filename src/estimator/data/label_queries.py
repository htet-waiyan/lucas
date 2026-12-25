"""Label synthetic queries with true counts, then build the training set.

Step 1 (label): run each query's SELECT COUNT(*) with a time limit, in
parallel. Results are appended to <labels.jsonl>, one line per query:
    {"id": ..., "sql": ..., "status": "ok" | "timeout" | "error",
     "count": int | null, "seconds": float}
Resumable: ids already in the labels file are skipped, so you can stop it
(Ctrl-C) and run the same command again.

Timeouts are kept in the file (status "timeout", with "limit_s"). Rerun only
them with a longer limit using --retry-timeouts. The new result is appended;
when an id appears more than once, the last line counts.

Step 2 (select): keep all queries with count > 0, plus a few with count = 0
(default: zeros make up at most 10% of the result), so the model also sees
empty results. Timeouts and errors are dropped.

Usage:
    python -m src.estimator.data.label_queries label data/synthetic_query/queries.jsonl \
        data/synthetic_query/labels.jsonl --workers 4 --timeout 10
    python -m src.estimator.data.label_queries label data/synthetic_query/queries.jsonl \
        data/synthetic_query/labels.jsonl --retry-timeouts --timeout 120
    python -m src.estimator.data.label_queries select data/synthetic_query/labels.jsonl \
        data/synthetic_query/train.jsonl --zero-share 0.1
    python -m src.estimator.data.label_queries report data/synthetic_query/labels.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

WORK_MEM = "256MB"
TEMP_FILE_LIMIT = "2GB"


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def latest_labels(path: Path) -> dict[str, dict]:
    """{id: row}, keeping the last row for each id (later retries win)."""
    return {r["id"]: r for r in read_jsonl(path)}


# ---------------------------------------------------------------- label

def _label_chunk(chunk: list[dict], timeout_s: int) -> list[dict]:
    """Run one chunk of queries on its own connection (one worker process)."""
    import psycopg

    out = []
    with psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True) as conn:
        conn.execute(f"SET statement_timeout = '{timeout_s}s'")
        conn.execute(f"SET work_mem = '{WORK_MEM}'")
        conn.execute(f"SET temp_file_limit = '{TEMP_FILE_LIMIT}'")
        for q in chunk:
            t0 = time.time()
            try:
                n = conn.execute(q["sql"]).fetchone()[0]
                status = "ok"
            except psycopg.errors.QueryCanceled:
                n, status = None, "timeout"
            except psycopg.Error as e:
                n, status = None, "error"
                print(f"{q['id']}: {str(e).strip()[:100]}", flush=True)
            out.append({"id": q["id"], "sql": q["sql"], "status": status, "count": n,
                        "seconds": round(time.time() - t0, 3), "limit_s": timeout_s})
    return out


def label(queries_path: Path, labels_path: Path, workers: int, timeout_s: int,
          retry_timeouts: bool = False, chunk_size: int = 50) -> None:
    done = latest_labels(labels_path)
    if retry_timeouts:
        todo = [r for r in done.values()
                if r["status"] == "timeout" and r.get("limit_s", 0) < timeout_s]
        print(f"retrying {len(todo)} timeouts with {timeout_s} s", flush=True)
    else:
        todo = [q for q in read_jsonl(queries_path) if q["id"] not in done]
        print(f"{len(done)} already labelled, {len(todo)} to do", flush=True)
    chunks = [todo[i:i + chunk_size] for i in range(0, len(todo), chunk_size)]
    labels_path.parent.mkdir(parents=True, exist_ok=True)

    t0, finished = time.time(), 0
    with ProcessPoolExecutor(workers) as pool, labels_path.open("a") as f:
        futures = [pool.submit(_label_chunk, c, timeout_s) for c in chunks]
        for fut in as_completed(futures):
            rows = fut.result()
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            finished += len(rows)
            rate = finished / (time.time() - t0)
            left = (len(todo) - finished) / rate if rate else 0
            print(f"{finished}/{len(todo)} done, {rate:.1f} q/s, "
                  f"about {left / 60:.0f} min left", flush=True)


# ---------------------------------------------------------------- select

def select(labels_path: Path, out_path: Path, zero_share: float, seed: int = 0) -> None:
    rows = list(latest_labels(labels_path).values())
    pos = [r for r in rows if r["status"] == "ok" and r["count"] > 0]
    zero = [r for r in rows if r["status"] == "ok" and r["count"] == 0]
    # zeros / (pos + zeros) <= zero_share
    n_zero = min(len(zero), int(zero_share * len(pos) / (1 - zero_share)))
    keep = pos + random.Random(seed).sample(zero, n_zero)
    keep.sort(key=lambda r: r["id"])
    with out_path.open("w") as f:
        for r in keep:
            f.write(json.dumps({"id": r["id"], "sql": r["sql"], "count": r["count"]},
                               ensure_ascii=False) + "\n")
    print(f"{len(pos)} with rows + {n_zero} empty = {len(keep)} saved to {out_path}")


def report(labels_path: Path) -> None:
    rows = list(latest_labels(labels_path).values())
    c = Counter("zero" if r["status"] == "ok" and r["count"] == 0 else r["status"]
                for r in rows)
    secs = sum(r["seconds"] for r in rows)
    print(f"{len(rows)} labelled: {dict(c)}; {secs / 3600:.1f} h of query time")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("label")
    a.add_argument("queries", type=Path)
    a.add_argument("labels", type=Path)
    a.add_argument("--workers", type=int, default=4)
    a.add_argument("--timeout", type=int, default=10, help="seconds per query")
    a.add_argument("--retry-timeouts", action="store_true",
                   help="rerun only queries that timed out with a shorter limit")
    s = sub.add_parser("select")
    s.add_argument("labels", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--zero-share", type=float, default=0.1)
    r = sub.add_parser("report")
    r.add_argument("labels", type=Path)
    args = ap.parse_args()

    if args.cmd == "label":
        label(args.queries, args.labels, args.workers, args.timeout, args.retry_timeouts)
    elif args.cmd == "select":
        select(args.labels, args.out, args.zero_share)
    else:
        report(args.labels)
