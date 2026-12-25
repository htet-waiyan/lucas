#!/usr/bin/env bash
# Rebuild everything in baseline/ (steps 3 to 9 of baseline/README.md).
# Each step resumes or overwrites safely. Needs the database (scripts/setup_db.sh).
#
#   scripts/collect_baseline.sh            # all steps
#   scripts/collect_baseline.sh estimates  # one step: estimates | counts | search | results
#
# The "counts" step (true cardinalities) is SLOW: days of query time for all
# 113 queries. It runs in the background; resume it with the same command.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
STEP=${1:-all}

if [[ $STEP == all || $STEP == estimates ]]; then
  echo "== PostgreSQL estimates (baseline/explain, baseline/cards)"
  $PY -m src.cardinality.write_subqueries data/join_order_benchmark/[0-9]*.sql > /dev/null
  $PY -m src.cardinality.collect_estimates
fi
if [[ $STEP == all || $STEP == counts ]]; then
  echo "== True counts (background; caffeinate keeps the Mac awake)"
  mkdir -p baseline/logs
  LOG="baseline/logs/counts_$(date +%Y-%m-%d_%H%M).log"
  nohup caffeinate -i $PY -m src.cardinality.collect_counts > "$LOG" 2>&1 &
  echo "Started (pid $!). Log: $LOG. Progress: $PY -m src.cardinality.collect_counts --report"
  echo "Run 'scripts/collect_baseline.sh search' and '... results' after it finishes."
  [[ $STEP == all ]] && exit 0
fi
if [[ $STEP == search ]]; then
  echo "== Search (DP, A*) and PostgreSQL's plans"
  for src in pg_est true; do
    $PY -m src.search.run_search dp --source $src
    $PY -m src.search.run_search astar --source $src
  done
  $PY -m src.search.pg_plan collect
  $PY -m src.search.pg_plan score
  $PY -m src.search.pg_plan score --source true
fi
if [[ $STEP == results ]]; then
  echo "== Results table (baseline/results/summary.md)"
  $PY -m src.results
fi
