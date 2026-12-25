# AIML589: LUCAS

**LUCAS** (Learned Uncertainty-aware Cardinality A* Search): join order
optimisation with a learned cardinality estimator (MSCN-style) whose
uncertainty guides A* search. Evaluated on the Join Order Benchmark (JOB).

LUCAS = `src/estimator/` (the learned estimator) + `src/search/lucas.py`
(A* with an uncertainty-aware cost). Folders are named by what they do.

## Layout

```
src/
  paths.py          all project paths
  core/             query graph, C_out cost model         (shared)
  search/           DP, A*, PostgreSQL's plan, run_search  (baselines)
                    lucas.py: uncertainty-aware A* search  (LUCAS, to do)
  cardinality/      PostgreSQL estimates and true counts for JOB sub-queries
  estimator/        learned cardinality estimator          (LUCAS)
    data/           join graph, value pools, synthetic queries, labelling
    features/       sample bitmaps, MSCN input vectors
    model/          MSCN model and training (to do)
  results.py        baseline results table
tests/              same folders as src/ (run: .venv/bin/python -m pytest -q)
scripts/            download / setup / generate scripts (below)
data/               JOB queries, synthetic training data (mostly not in git)
baseline/           baseline outputs and build notes
proposal/           project proposal
```

## Setup from scratch

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
scripts/download_job.sh              # JOB queries (pinned commit)
scripts/download_imdb.sh             # IMDb CSVs, 1.2 GB download, kept outside the repo
scripts/setup_db.sh                  # PostgreSQL database "imdb" (10 to 30 min)
scripts/collect_baseline.sh          # baseline/: estimates, true counts (days), search, results
scripts/generate_training_data.sh    # data/synthetic_query/: training data (about 32 h)
```

Details: [setup_job_imdb.md](setup_job_imdb.md), [baseline/README.md](baseline/README.md).

## Not in git

Large or generated files are listed in [.gitignore](.gitignore); each has a
script above to download or rebuild it. Two of them take days of query time
to rebuild, so keep a backup outside git:

- `baseline/cards/` and `baseline/count_status/` (true counts for JOB sub-queries)
- `data/synthetic_query/labels.jsonl` (true counts for the training queries)

Make the backup with:

```sh
tar -czf backups/slow_data_$(date +%Y-%m-%d).tar.gz baseline/cards baseline/count_status data/synthetic_query/labels.jsonl
```
