"""Unit & integration tests for the unified Phase 05 + Phase 07 pipeline."""

import json
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from kavachx_ml.contracts import load_contracts
from kavachx_ml.phase5_7_unified import (
    compute_drift_telemetry,
    evaluate_conformal_binary,
    run_phase5_7_unified,
)


def _make_synthetic_splits(root: Path, n_per_split: int = 240) -> None:
    feature_contract, label_taxonomy = load_contracts()
    features = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]
    families = [f for f in label_taxonomy["canonical_families"] if f != "Unsupported"]
    rng = np.random.default_rng(123)

    splits_dir = root / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)

    for split_name in ("train", "validation", "calibration", "test"):
        rows = {}
        y_bin = rng.integers(0, 2, size=n_per_split)
        for j, fname in enumerate(features):
            base = rng.normal(loc=0.0, scale=1.0, size=n_per_split)
            # Make first 3 features informative
            if j < 3:
                base = base + y_bin * 2.5
            rows[fname] = base.astype(np.float32)

        df = pd.DataFrame(rows)
        df["binary_label"] = y_bin
        # Map 0 -> Benign, 1 -> cycling through attack families
        attack_fams = [f for f in families if f != "Benign"]
        fam_col = []
        for idx, b in enumerate(y_bin):
            fam_col.append("Benign" if b == 0 else attack_fams[idx % len(attack_fams)])
        df["canonical_family"] = fam_col
        df["raw_label"] = fam_col
        df.to_parquet(splits_dir / f"{split_name}.parquet", index=False)


def test_conformal_binary_guarantees_coverage():
    rng = np.random.default_rng(42)
    y_cal = rng.integers(0, 2, size=1000)
    p_cal = np.clip(y_cal * 0.8 + (1 - y_cal) * 0.2 + rng.normal(0, 0.08, size=1000), 0.01, 0.99)
    y_test = rng.integers(0, 2, size=1000)
    p_test = np.clip(y_test * 0.8 + (1 - y_test) * 0.2 + rng.normal(0, 0.08, size=1000), 0.01, 0.99)

    res = evaluate_conformal_binary(p_cal, y_cal, p_test, y_test, alpha=0.05, argmax_threshold=0.5)
    assert res["empirical_coverage"] >= 0.92
    assert "ablation_e4_argmax_vs_conformal" in res


def test_drift_telemetry_detects_shift():
    rng = np.random.default_rng(7)
    ref = rng.normal(0.0, 1.0, size=(500, 3))
    cur = ref.copy()
    cur[:, 0] += 3.0  # strong shift on f0
    res = compute_drift_telemetry(ref, cur, ["f0", "f1", "f2"])
    assert "f0" in res["significant_drift_features"]


def test_run_phase5_7_unified_end_to_end():
    tmp = Path(tempfile.mkdtemp(prefix="kavachx_p57_"))
    try:
        data_dir = tmp / "data"
        out_dir = tmp / "out"
        _make_synthetic_splits(data_dir, n_per_split=240)
        report = run_phase5_7_unified(
            data_dir=data_dir,
            output_dir=out_dir,
            threads=2,
            seed=42,
            max_train_rows=240,
            max_eval_rows=240,
            replication_seeds=[42, 43],
            alpha=0.05,
        )
        assert (out_dir / "phase5_7_unified_report.json").exists()
        assert (out_dir / "phase5_7_summary.md").exists()
        assert (out_dir / "conformal_binary.json").exists()
        assert (out_dir / "conformal_multiclass.json").exists()
        assert (out_dir / "isolation_forest.joblib").exists()
        assert (out_dir / "champion_binary.onnx").exists()
        assert (out_dir / "champion_multiclass.onnx").exists()
        assert report["phase7_onnx_benchmark"]["binary"]["parity_pass"] is True
        assert report["phase7_onnx_benchmark"]["multiclass"]["parity_pass"] is True
        assert len(report["phase7_seed_replication"]["per_seed"]) == 2
        loaded = json.loads((out_dir / "phase5_7_unified_report.json").read_text(encoding="utf-8"))
        assert loaded["pipeline"] == "phase5_7_unified"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
