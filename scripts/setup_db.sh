#!/usr/bin/env bash
# Create the PostgreSQL database "imdb": tables, CSV load, FK indexes, statistics.
# Needs: PostgreSQL running, scripts/download_job.sh and scripts/download_imdb.sh done.
# Takes 10 to 30 minutes. See setup_job_imdb.md for details.
#
#   scripts/setup_db.sh
#   DB=imdb JOB_DATA=/path/to/job_data scripts/setup_db.sh
set -euo pipefail
cd "$(dirname "$0")/.."

DB=${DB:-imdb}
JOB_DATA=${JOB_DATA:-$HOME/Developer/Workspace/job_data}
CSV=$JOB_DATA/csv
JOB=data/join_order_benchmark

if psql -lqt | cut -d '|' -f1 | grep -qw "$DB"; then
  echo "Database $DB already exists. Drop it first (dropdb $DB) to rebuild."; exit 1
fi
createdb "$DB"
psql -q -d "$DB" -f "$JOB/schema.sql"
for t in aka_name aka_title cast_info char_name comp_cast_type company_name \
         company_type complete_cast info_type keyword kind_type link_type \
         movie_companies movie_info movie_info_idx movie_keyword movie_link \
         name person_info role_type title; do
  echo "Loading $t ..."
  psql -q -d "$DB" -c "\\copy $t from '$CSV/$t.csv' csv escape '\\'"
done
psql -q -d "$DB" -f "$JOB/fkindexes.sql"
psql -q -d "$DB" -c 'VACUUM ANALYZE;'
psql -d "$DB" -c 'SELECT COUNT(*) AS title_rows FROM title;'     # about 2.5 million
echo "Database $DB is ready."
