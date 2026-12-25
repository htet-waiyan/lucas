"""Collect true cardinalities (baseline step 8). Safe to run overnight.

For every connected sub-query, run SELECT COUNT(*) and save the result as
"true" in baseline/cards/<query>.json (the "pg_est" values are kept).

How it stays safe:
  - Resumable: sub-queries that already have a "true" value are skipped.
    Stop it any time (Ctrl-C, crash, reboot) and run the same command again.
  - Saves often: every 30 seconds, written to a temp file and renamed, so a
    crash never leaves a half-written JSON file.
  - Time limit per sub-query, in passes: pass 1 gives each sub-query 60 s,
    pass 2 retries the ones that timed out with 10 min, pass 3 with 60 min.
    Most sub-queries are fast, so slow ones do not block the rest.
  - Retries on lost connections (e.g. the database restarted), waiting
    longer each time.
  - Temp file limit per sub-query, because the disk is nearly full. A
    sub-query that needs more is marked "too_big" and not retried (more
    time will not help). Raise TEMP_FILE_LIMIT to retry them.
  - Other errors (e.g. bad SQL) are logged and not retried.

What it tried is kept in baseline/count_status/<query>.json:
    {"ci-n": {"status": "timeout", "limit_s": 60, "seconds": 60.0}, ...}

Usage:
    python -m src.cardinality.collect_counts                 # all queries, all passes
    python -m src.cardinality.collect_counts 1a 2a           # some queries
    python -m src.cardinality.collect_counts --workers 4     # queries in parallel (default 4)
    python -m src.cardinality.collect_counts --passes 60 600 3600
    python -m src.cardinality.collect_counts --report        # progress only, no counting
    DB=imdb python -m src.cardinality.collect_counts         # database name (default imdb)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from src.core.cost import CARDS_DIR, ROOT, key
from src.core.query_graph import parse_file

from src.paths import COUNT_STATUS_DIR as STATUS_DIR, JOB_DIR

SAVE_EVERY_S = 30
RECONNECT_TRIES = 8                     # waits 5, 10, 20, ... up to 5 min
TEMP_FILE_LIMIT = "2GB"
WORK_MEM = "256MB"


def job_queries() -> list[str]:
    names = [p.stem for p in JOB_DIR.glob("*.sql") if p.stem[0].isdigit()]
    return sorted(names, key=lambda q: (int(q[:-1]), q[-1]))


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def write_json(path: Path, data: dict) -> None:
    """Write to a temp file, then rename: the file is never half-written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- database

def connect():
    import psycopg
    conn = psycopg.connect(dbname=os.environ.get("DB", "imdb"), autocommit=True)
    conn.execute(f"SET temp_file_limit = '{TEMP_FILE_LIMIT}'")
    conn.execute(f"SET work_mem = '{WORK_MEM}'")
    return conn


def connect_with_retry(query: str):
    import psycopg
    wait = 5
    for attempt in range(1, RECONNECT_TRIES + 1):
        try:
            return connect()
        except psycopg.OperationalError as e:
            log(f"{query}: cannot connect (try {attempt}/{RECONNECT_TRIES}): "
                f"{str(e).strip()[:100]}. Waiting {wait}s")
            time.sleep(wait)
            wait = min(wait * 2, 300)
    raise RuntimeError(f"{query}: gave up connecting after {RECONNECT_TRIES} tries")


def run_count(conn, sql: str, limit_s: int):
    """Returns (status, value). status: ok, timeout, too_big or error."""
    import psycopg
    try:
        conn.execute(f"SET statement_timeout = '{limit_s}s'")
        return "ok", conn.execute(sql).fetchone()[0]
    except psycopg.errors.QueryCanceled:
        return "timeout", None
    except psycopg.errors.ConfigurationLimitExceeded:     # temp_file_limit
        return "too_big", None
    except psycopg.errors.DiskFull:
        return "too_big", None
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise                                             # connection lost: caller retries
    except psycopg.Error as e:
        return "error", str(e).strip().splitlines()[0][:200]


# ---------------------------------------------------------------- one query

def todo(query: str, limit_s: int) -> list[str]:
    """Sub-query keys with no true count yet, not yet tried at this limit or more."""
    cards = read_json(CARDS_DIR / f"{query}.json")
    status = read_json(STATUS_DIR / f"{query}.json")
    out = []
    for k, v in cards.items():
        if v.get("true") is not None:
            continue
        st = status.get(k, {})
        if st.get("status") in ("error", "too_big"):
            continue                                       # not retried: more time will not help
        if st.get("limit_s", 0) >= limit_s:
            continue                                       # already failed at this limit
        out.append(k)
    return sorted(out, key=lambda k: (k.count("-"), k))    # small sub-queries first


def count_query(query: str, limit_s: int) -> dict:
    """Count every pending sub-query of one query. Runs in a worker process."""
    import psycopg
    keys = todo(query, limit_s)
    summary = {"query": query, "done": 0, "timeout": 0, "too_big": 0, "error": 0,
               "left": len(keys), "seconds": 0.0}
    if not keys:
        return summary

    g = parse_file(JOB_DIR / f"{query}.sql")
    sql_of = {key(s): g.subquery_sql(s) for s in g.connected_subsets()}
    cards_path, status_path = CARDS_DIR / f"{query}.json", STATUS_DIR / f"{query}.json"
    cards, status = read_json(cards_path), read_json(status_path)

    t_start = last_save = time.time()
    conn = connect_with_retry(query)
    i = 0
    try:
        while i < len(keys):
            k = keys[i]
            t = time.time()
            try:
                result, value = run_count(conn, sql_of[k], limit_s)
            except (psycopg.OperationalError, psycopg.InterfaceError) as e:
                log(f"{query}: connection lost at {k}: {str(e).strip()[:100]}. Reconnecting")
                try:
                    conn.close()
                except Exception:
                    pass
                conn = connect_with_retry(query)
                continue                                   # same sub-query again
            took = round(time.time() - t, 2)
            if result == "ok":
                cards[k]["true"] = value
                status.pop(k, None)
                summary["done"] += 1
            else:
                status[k] = {"status": result, "limit_s": limit_s, "seconds": took}
                if result == "error":
                    status[k]["message"] = value
                    log(f"{query}: ERROR on {k}: {value}")
                summary[result] += 1
            i += 1
            if time.time() - last_save > SAVE_EVERY_S:
                write_json(cards_path, cards)
                write_json(status_path, status)
                last_save = time.time()
    finally:
        write_json(cards_path, cards)
        write_json(status_path, status)
        try:
            conn.close()
        except Exception:
            pass
    summary["left"] = 0
    summary["seconds"] = round(time.time() - t_start, 1)
    return summary


# ---------------------------------------------------------------- report

def report(queries: list[str]) -> None:
    total = have = 0
    by_status: dict[str, int] = {}
    unfinished = []
    for q in queries:
        cards = read_json(CARDS_DIR / f"{q}.json")
        status = read_json(STATUS_DIR / f"{q}.json")
        n, h = len(cards), sum(v.get("true") is not None for v in cards.values())
        total, have = total + n, have + h
        for st in status.values():
            name = f"{st['status']} at {st['limit_s']}s" if st["status"] != "error" else "error"
            by_status[name] = by_status.get(name, 0) + 1
        if h < n:
            unfinished.append(f"{q} ({n - h})")
    print(f"True counts: {have:,} of {total:,} sub-queries ({100 * have / max(total, 1):.1f}%)")
    for name, n in sorted(by_status.items()):
        print(f"  {name}: {n}")
    if unfinished:
        print(f"Queries not finished ({len(unfinished)}): {', '.join(unfinished)}")


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--passes", type=int, nargs="+", default=[60, 600, 3600],
                    help="time limit per sub-query in seconds, one per pass")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    queries = args.queries or job_queries()

    if args.report:
        report(queries)
        sys.exit()

    log(f"Start: {len(queries)} queries, {args.workers} workers, passes {args.passes}s, "
        f"temp_file_limit {TEMP_FILE_LIMIT}, work_mem {WORK_MEM}")
    for p, limit in enumerate(args.passes, 1):
        pending = [q for q in queries if todo(q, limit)]
        n_keys = sum(len(todo(q, limit)) for q in pending)
        log(f"Pass {p} (limit {limit}s): {n_keys:,} sub-queries in {len(pending)} queries")
        if not pending:
            continue
        # Big queries first, so they do not all start at the end.
        pending.sort(key=lambda q: -len(todo(q, limit)))
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(count_query, q, limit): q for q in pending}
            finished = 0
            for f in as_completed(futures):
                q = futures[f]
                finished += 1
                try:
                    s = f.result()
                    log(f"[{finished}/{len(pending)}] {q}: {s['done']} counted, "
                        f"{s['timeout']} timeout, {s['too_big']} too big, "
                        f"{s['error']} error, {s['seconds']}s")
                except Exception as e:
                    log(f"[{finished}/{len(pending)}] {q}: FAILED: {e}")
    log("All passes done.")
    report(queries)
