#!/usr/bin/env bash
# Rebuild the LUCAS training data in data/synthetic_query/.
# Needs the database (scripts/setup_db.sh) and the JOB queries.
#
#   scripts/generate_training_data.sh            # all steps
#   scripts/generate_training_data.sh label      # one step (see list below)
#
# Steps: graph | pools | queries | samples | spec | label | retry | select
# "label" (about 16 h) and "retry" (about 16 h) are slow; both resume if stopped.
# Tracked in git (do not regenerate unless you mean to): join_graph.json,
# feature_spec.json, sample_ids.json. "samples" rebuilds the bitmap samples in
# PostgreSQL from sample_ids.json, so they stay the same.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
D=data/synthetic_query
STEP=${1:-all}
N_QUERIES=35000
SEED=0
run() { [[ $STEP == all || $STEP == "$1" ]]; }

mkdir -p $D
run graph   && $PY -m src.estimator.data.join_graph data/join_order_benchmark $D/join_graph.json > /dev/null
run pools   && $PY -m src.estimator.data.value_pools $D/value_pools.json
run queries && $PY -m src.estimator.data.synth_queries $D/queries.jsonl --n $N_QUERIES --seed $SEED
if run samples; then
  if [ -f $D/sample_ids.json ]; then
    $PY -m src.estimator.features.bitmaps create $D/sample_ids.json --from-ids
  else
    $PY -m src.estimator.features.bitmaps create $D/sample_ids.json
  fi
fi
run spec    && $PY -m src.estimator.features.featurize spec $D/feature_spec.json
run label   && caffeinate -i $PY -m src.estimator.data.label_queries label $D/queries.jsonl $D/labels.jsonl --workers 4 --timeout 10
run retry   && caffeinate -i $PY -m src.estimator.data.label_queries label $D/queries.jsonl $D/labels.jsonl --workers 4 --timeout 60 --retry-timeouts
run select  && $PY -m src.estimator.data.label_queries select $D/labels.jsonl $D/train.jsonl --zero-share 0.1
run select  && $PY -m src.estimator.data.label_queries report $D/labels.jsonl
true
