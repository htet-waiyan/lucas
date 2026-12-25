"""All project paths in one place (absolute, so code works from any folder)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# inputs
DATA_DIR = ROOT / "data"
JOB_DIR = DATA_DIR / "join_order_benchmark"      # scripts/download_job.sh
SYNTH_DIR = DATA_DIR / "synthetic_query"         # scripts/generate_training_data.sh

# baseline outputs (scripts/collect_baseline.sh)
BASELINE_DIR = ROOT / "baseline"
CARDS_DIR = BASELINE_DIR / "cards"
COUNT_STATUS_DIR = BASELINE_DIR / "count_status"
EXPLAIN_DIR = BASELINE_DIR / "explain"
PLANS_DIR = BASELINE_DIR / "pg_plans"
RESULTS_DIR = BASELINE_DIR / "results"

# trained models (python -m src.estimator.model.train)
MODELS_DIR = ROOT / "models"
