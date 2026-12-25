#!/usr/bin/env bash
# Download the 113 JOB queries + schema.sql + fkindexes.sql into data/join_order_benchmark/.
# Source: https://github.com/gregrahn/join-order-benchmark (pinned commit below).
#
#   scripts/download_job.sh
set -euo pipefail
cd "$(dirname "$0")/.."

REPO=https://github.com/gregrahn/join-order-benchmark.git
COMMIT=a39603662e023e449cb2121997a5034df9e02ebf     # HEAD on 24 Dec 2026
OUT=data/join_order_benchmark

if [ "$(ls "$OUT"/*.sql 2>/dev/null | wc -l)" -ge 115 ]; then
  echo "$OUT already has the queries. Nothing to do."; exit 0
fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git clone --quiet "$REPO" "$TMP/job"
git -C "$TMP/job" checkout --quiet "$COMMIT"
mkdir -p "$OUT"
cp "$TMP"/job/*.sql "$OUT"/
echo "Copied $(ls "$OUT"/*.sql | wc -l | tr -d ' ') .sql files to $OUT (113 queries + schema + fkindexes)."
