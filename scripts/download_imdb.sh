#!/usr/bin/env bash
# Download the May 2013 IMDb CSV files used in the JOB paper (about 1.2 GB,
# 4.8 GB unpacked). They are kept OUTSIDE the repo.
#
#   scripts/download_imdb.sh                    # to $JOB_DATA (default below)
#   JOB_DATA=/path/to/job_data scripts/download_imdb.sh
set -euo pipefail

JOB_DATA=${JOB_DATA:-$HOME/Developer/Workspace/job_data}
URL=https://event.cwi.nl/da/job/imdb.tgz            # link checked 24 Dec 2026

mkdir -p "$JOB_DATA/csv"
if [ "$(ls "$JOB_DATA"/csv/*.csv 2>/dev/null | wc -l)" -ge 21 ]; then
  echo "$JOB_DATA/csv already has the 21 CSV files. Nothing to do."; exit 0
fi
[ -f "$JOB_DATA/imdb.tgz" ] || curl -L --fail -o "$JOB_DATA/imdb.tgz" "$URL"
tar -xzf "$JOB_DATA/imdb.tgz" -C "$JOB_DATA/csv"
echo "Unpacked $(ls "$JOB_DATA"/csv/*.csv | wc -l | tr -d ' ') CSV files to $JOB_DATA/csv"
