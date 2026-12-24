import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ML_DIR = Path(__file__).resolve().parent.parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from kavachx_ml.contracts import load_contracts
from kavachx_ml.run import parse_args, run_pipeline


def _write_synthetic_splits(splits_dir: Path, seed: int = 42):
    splits_dir.mkdir(parents=True, exist_ok=True)
    fc, _ = load_contracts()
    net_cols = [f["name"] for f in fc["tracks"]["network"]["features"]]
    rng = np.random.default_rng(seed)
    families = ["Benign", "DDoS", "DoS", "Mirai"]

    for name, n_rows in [("train", 160), ("validation", 60), ("calibration", 60), ("test", 60)]:
        df = pd.DataFrame({c: rng.uniform(0, 10, size=n_rows).astype("float32") for c in net_cols})
        # Simulate 100%-missing columns like CICIoT2023 CSV.zip
        df["flow_duration"] = np.nan
        df["srate"] = np.nan
        df["drate"] = np.nan

        # Simulate missing rare classes in calibration/test like CICIoT2023 GroupHashSplit
        if name in ("calibration", "test"):
            labels = ["Benign" if i % 2 == 0 else "DDoS" for i in range(n_rows)]
        else:
            labels = [families[i % len(families)] for i in range(n_rows)]
        # Make Benign vs Attack separable in synthetic test
        for idx, lbl in enumerate(labels):
            if lbl == "Benign":
                df.loc[idx, "rate"] = float(rng.uniform(0, 2))
                df.loc[idx, "syn_count"] = 0.0
            else:
                df.loc[idx, "rate"] = float(rng.uniform(50, 100))
                df.loc[idx, "syn_count"] = float(families.index(lbl) * 10)

        df["canonical_family"] = labels
        df["binary_label"] = [0 if l == "Benign" else 1 for l in labels]
        pq.write_table(pa.Table.from_pandas(df, preserve_index=False), splits_dir / f"{name}.parquet")


def test_phase2_train_tune_calibrate_evaluate_e2e(tmp_path: Path):
    data_dir = tmp_path / "splits"
    out_dir = tmp_path / "out"
    _write_synthetic_splits(data_dir)
    cfg = ML_DIR / "configs" / "ciciot2023_phase2.yaml"

    # 1. Train all 4 candidate families + majority on both binary and multiclass
    args_train = parse_args([
        "--task", "train",
        "--config", str(cfg),
        "--data-dir", str(data_dir),
        "--output-dir", str(out_dir),
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args_train) == 0

    bin_metrics = json.loads((out_dir / "baseline_metrics_binary.json").read_text(encoding="utf-8"))
    assert "flow_duration" in bin_metrics["dropped_empty_features"]
    for fam in ("majority", "logreg", "rf", "lightgbm", "xgboost"):
        assert fam in bin_metrics["candidates"]

    # 2. Optuna tune (2 trials for fast unit test)
    args_tune = parse_args([
        "--task", "tune",
        "--config", str(cfg),
        "--data-dir", str(data_dir),
        "--output-dir", str(out_dir),
        "--target-task", "binary",
        "--model-family", "lightgbm",
        "--n-trials", "2",
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args_tune) == 0
    assert (out_dir / "best_params_binary_lightgbm.json").exists()

    # 3. Calibrate + Frozen Test Evaluation
    args_eval = parse_args([
        "--task", "evaluate",
        "--config", str(cfg),
        "--data-dir", str(data_dir),
        "--output-dir", str(out_dir),
        "--model-family", "lightgbm",
        "--seed", "42",
    ])
    assert run_pipeline(args_eval) == 0
    eval_rep = json.loads((out_dir / "evaluation_report_binary.json").read_text(encoding="utf-8"))
    assert "ece" in eval_rep["test_metrics"]
    assert "promotion_gates" in eval_rep
    assert (out_dir / "model_card_binary.md").exists()
    assert (out_dir / "model_card_multiclass.md").exists()
