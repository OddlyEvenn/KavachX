"""Unified Phase 05 (Trustworthy AI & MLOps) + Phase 07 (3-Seed Replication & ONNX Benchmark) pipeline.

Designed to run as a single self-contained miniHPC job using `splits.zip` (0 GPU, 28 CPU cores, 16 GiB RAM),
as well as locally on synthetic test splits via pytest.
"""

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import onnxruntime as ort
from scipy.stats import ks_2samp
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, roc_auc_score

from kavachx_ml.manifest import sha256_file, write_json_atomic
from kavachx_ml.metrics import (
    compute_binary_metrics,
    compute_multiclass_metrics,
    select_threshold_for_fpr,
)
from kavachx_ml.training import (
    _build_estimator,
    _fit_temperature_scaler,
    _read_split_df,
    prepare_training_matrices,
)

logger = logging.getLogger("kavachx_ml.phase5_7")


def _unwrap_lgbm_booster(estimator: Any):
    """Extract underlying LightGBM Booster from Pipeline/CalibratedClassifierCV/LGBMClassifier."""
    cur = estimator
    if hasattr(cur, "calibrated_classifiers_") and cur.calibrated_classifiers_:
        cur = cur.calibrated_classifiers_[0].estimator
    if hasattr(cur, "named_steps") and "clf" in cur.named_steps:
        cur = cur.named_steps["clf"]
    if hasattr(cur, "base_estimator"):
        cur = cur.base_estimator
    if hasattr(cur, "booster_"):
        return cur.booster_
    raise ValueError(f"Could not unwrap LightGBM booster from {type(estimator)}")


def _extract_preprocessed_matrix(estimator: Any, X: np.ndarray) -> np.ndarray:
    """Apply Pipeline imputer/scaler if present so pred_contrib receives the exact feature matrix."""
    if hasattr(estimator, "calibrated_classifiers_") and estimator.calibrated_classifiers_:
        estimator = estimator.calibrated_classifiers_[0].estimator
    if hasattr(estimator, "named_steps"):
        out = X
        for name, step in estimator.named_steps.items():
            if name == "clf":
                break
            out = step.transform(out)
        return out
    return X


def compute_split_conformal_quantile(scores: np.ndarray, alpha: float = 0.05) -> float:
    """Finite-sample split conformal quantile: ceil((n + 1) * (1 - alpha)) / n."""
    n = len(scores)
    if n == 0:
        return 1.0
    level = min(1.0, max(0.0, float(np.ceil((n + 1) * (1.0 - alpha)) / n)))
    return float(np.quantile(scores, level, method="higher"))


def evaluate_conformal_binary(
    probs_cal: np.ndarray,
    y_cal: np.ndarray,
    probs_test: np.ndarray,
    y_test: np.ndarray,
    alpha: float = 0.05,
    argmax_threshold: float = 0.5,
) -> Dict[str, Any]:
    """Run split conformal prediction for binary classification and compare vs argmax/thresholding."""
    y_cal_int = np.asarray(y_cal, dtype=int)
    y_test_int = np.asarray(y_test, dtype=int)

    # Nonconformity score: 1 - P(Y = y_true | x)
    cal_p_true = np.where(y_cal_int == 1, probs_cal, 1.0 - probs_cal)
    cal_scores = 1.0 - cal_p_true
    q_hat = compute_split_conformal_quantile(cal_scores, alpha=alpha)

    # Prediction set C(x) = {c in {0, 1} : 1 - P(Y=c|x) <= q_hat}
    in_0 = (1.0 - (1.0 - probs_test)) <= q_hat  # i.e. probs_test <= q_hat? Wait: P(0|x) = 1 - p, score = p <= q_hat
    in_0 = probs_test <= q_hat
    in_1 = (1.0 - probs_test) <= q_hat

    covered = np.where(y_test_int == 1, in_1, in_0)
    set_sizes = in_0.astype(int) + in_1.astype(int)

    singleton_mask = set_sizes == 1
    empty_mask = set_sizes == 0
    multi_mask = set_sizes == 2

    # E4 Ablation: Conformal HIGH alert = singleton {1}; Argmax HIGH alert = probs_test >= argmax_threshold
    benign_mask = y_test_int == 0
    attack_mask = y_test_int == 1
    n_benign = max(int(np.sum(benign_mask)), 1)
    n_attack = max(int(np.sum(attack_mask)), 1)

    argmax_high = probs_test >= argmax_threshold
    conformal_high = in_1 & (~in_0)  # singleton {1}
    conformal_uncertain = multi_mask | empty_mask

    argmax_false_high = int(np.sum(argmax_high & benign_mask))
    conformal_false_high = int(np.sum(conformal_high & benign_mask))
    false_high_reduction_pct = (
        round((argmax_false_high - conformal_false_high) / max(argmax_false_high, 1) * 100.0, 2)
        if argmax_false_high > 0
        else 0.0
    )

    return {
        "alpha": alpha,
        "target_coverage": round(1.0 - alpha, 4),
        "q_hat": round(q_hat, 6),
        "calibration_n": int(len(y_cal_int)),
        "test_n": int(len(y_test_int)),
        "empirical_coverage": round(float(np.mean(covered)), 6),
        "avg_set_size": round(float(np.mean(set_sizes)), 6),
        "singleton_rate": round(float(np.mean(singleton_mask)), 6),
        "empty_set_rate": round(float(np.mean(empty_mask)), 6),
        "abstention_rate": round(float(np.mean(conformal_uncertain)), 6),
        "ablation_e4_argmax_vs_conformal": {
            "argmax_threshold": round(float(argmax_threshold), 4),
            "argmax_false_high_count": argmax_false_high,
            "argmax_false_high_fpr": round(argmax_false_high / n_benign, 6),
            "argmax_attack_recall": round(float(np.sum(argmax_high & attack_mask)) / n_attack, 6),
            "conformal_false_high_count": conformal_false_high,
            "conformal_false_high_fpr": round(conformal_false_high / n_benign, 6),
            "conformal_singleton_attack_recall": round(
                float(np.sum(conformal_high & attack_mask)) / n_attack, 6
            ),
            "false_high_reduction_pct": false_high_reduction_pct,
        },
    }


def evaluate_conformal_multiclass(
    proba_cal: np.ndarray,
    y_cal: np.ndarray,
    proba_test: np.ndarray,
    y_test: np.ndarray,
    class_names: List[str],
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Run split conformal prediction for multiclass family classification."""
    y_cal_int = np.asarray(y_cal, dtype=int)
    y_test_int = np.asarray(y_test, dtype=int)
    n_classes = proba_cal.shape[1]

    valid_cal = (y_cal_int >= 0) & (y_cal_int < n_classes)
    y_cal_v = y_cal_int[valid_cal]
    p_cal_v = proba_cal[valid_cal]

    cal_scores = 1.0 - p_cal_v[np.arange(len(y_cal_v)), y_cal_v]
    q_hat = compute_split_conformal_quantile(cal_scores, alpha=alpha)

    in_set = (1.0 - proba_test) <= q_hat
    set_sizes = np.sum(in_set, axis=1)

    valid_test = (y_test_int >= 0) & (y_test_int < n_classes)
    covered = in_set[np.arange(len(y_test_int))[valid_test], y_test_int[valid_test]]

    return {
        "alpha": alpha,
        "target_coverage": round(1.0 - alpha, 4),
        "q_hat": round(q_hat, 6),
        "n_classes": int(n_classes),
        "class_names": class_names,
        "calibration_n": int(len(y_cal_v)),
        "test_n": int(len(y_test_int)),
        "empirical_coverage": round(float(np.mean(covered)), 6) if len(covered) > 0 else 0.0,
        "avg_set_size": round(float(np.mean(set_sizes)), 6),
        "singleton_rate": round(float(np.mean(set_sizes == 1)), 6),
        "empty_set_rate": round(float(np.mean(set_sizes == 0)), 6),
        "abstention_rate": round(float(np.mean(set_sizes != 1)), 6),
    }


def run_isolation_forest_anomaly(
    X_train: np.ndarray,
    y_train_bin: np.ndarray,
    X_test: np.ndarray,
    y_test_bin: np.ndarray,
    output_dir: Path,
    threads: int = 8,
    seed: int = 42,
) -> Dict[str, Any]:
    """Fit IsolationForest on benign train traffic and evaluate zero-day anomaly separation on test."""
    t0 = time.perf_counter()
    benign_train = X_train[y_train_bin == 0]
    if len(benign_train) == 0:
        benign_train = X_train

    rng = np.random.default_rng(seed)
    fit_cap = min(100_000, len(benign_train))
    if len(benign_train) > fit_cap:
        idx = rng.choice(len(benign_train), size=fit_cap, replace=False)
        benign_fit = benign_train[idx]
    else:
        benign_fit = benign_train

    iso = IsolationForest(
        n_estimators=100,
        max_samples=min(256, len(benign_fit)),
        contamination=0.05,
        n_jobs=threads,
        random_state=seed,
    )
    iso.fit(benign_fit)

    # Higher score = more anomalous
    test_cap = min(200_000, len(X_test))
    if len(X_test) > test_cap:
        t_idx = rng.choice(len(X_test), size=test_cap, replace=False)
        X_eval, y_eval = X_test[t_idx], y_test_bin[t_idx]
    else:
        X_eval, y_eval = X_test, y_test_bin

    anomaly_scores = -iso.decision_function(X_eval)
    preds = (iso.predict(X_eval) == -1).astype(int)

    benign_mask = y_eval == 0
    attack_mask = y_eval == 1
    benign_fpr = float(np.sum((preds == 1) & benign_mask)) / max(int(np.sum(benign_mask)), 1)
    attack_det = float(np.sum((preds == 1) & attack_mask)) / max(int(np.sum(attack_mask)), 1)

    has_both = len(np.unique(y_eval)) > 1
    pr_auc = float(average_precision_score(y_eval, anomaly_scores)) if has_both else 0.0
    roc_auc = float(roc_auc_score(y_eval, anomaly_scores)) if has_both else 0.0

    model_path = output_dir / "isolation_forest.joblib"
    joblib.dump(iso, model_path, compress=3)

    return {
        "fit_benign_rows": int(len(benign_fit)),
        "eval_rows": int(len(X_eval)),
        "train_sec": round(time.perf_counter() - t0, 3),
        "benign_fpr": round(benign_fpr, 6),
        "attack_detection_rate": round(attack_det, 6),
        "pr_auc": round(pr_auc, 6),
        "roc_auc": round(roc_auc, 6),
        "model_path": str(model_path),
    }


def compute_treeshap_attributions(
    estimator: Any,
    X_sample: np.ndarray,
    feature_names: List[str],
) -> Dict[str, Any]:
    """Compute exact TreeSHAP attributions via LightGBM native C++ pred_contrib=True and measure latency."""
    booster = _unwrap_lgbm_booster(estimator)
    X_prep = _extract_preprocessed_matrix(estimator, X_sample)

    t0 = time.perf_counter()
    contrib = booster.predict(X_prep, pred_contrib=True)
    batch_elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Last column is bias/expected_value; for binary LGBM shape is (n, n_features + 1)
    if contrib.ndim == 2 and contrib.shape[1] == len(feature_names) + 1:
        shap_vals = contrib[:, :-1]
    else:
        shap_vals = contrib[:, : len(feature_names)]

    mean_abs = np.mean(np.abs(shap_vals), axis=0)
    order = np.argsort(mean_abs)[::-1]
    top_features = [
        {
            "feature": feature_names[int(i)],
            "mean_abs_shap": round(float(mean_abs[int(i)]), 6),
        }
        for i in order[:10]
    ]

    # Single-row latency benchmark
    n_bench = min(50, len(X_prep))
    latencies: List[float] = []
    for i in range(n_bench):
        ts = time.perf_counter()
        booster.predict(X_prep[i : i + 1], pred_contrib=True)
        latencies.append((time.perf_counter() - ts) * 1000.0)

    return {
        "n_samples": int(len(X_prep)),
        "batch_total_ms": round(batch_elapsed_ms, 3),
        "single_row_p50_ms": round(float(np.percentile(latencies, 50)), 4) if latencies else 0.0,
        "single_row_p95_ms": round(float(np.percentile(latencies, 95)), 4) if latencies else 0.0,
        "top_10_features": top_features,
    }


def compute_drift_telemetry(
    X_ref: np.ndarray,
    X_cur: np.ndarray,
    feature_names: List[str],
    n_bins: int = 10,
) -> Dict[str, Any]:
    """Compute PSI and two-sample KS drift telemetry across all active features."""
    eps = 1e-6
    per_feature: List[Dict[str, Any]] = []
    significant_drift: List[str] = []
    moderate_drift: List[str] = []

    for j, fname in enumerate(feature_names):
        ref_col = X_ref[:, j]
        cur_col = X_cur[:, j]
        ref_col = ref_col[np.isfinite(ref_col)]
        cur_col = cur_col[np.isfinite(cur_col)]
        if len(ref_col) < 20 or len(cur_col) < 20:
            continue

        quantiles = np.linspace(0.0, 1.0, n_bins + 1)
        edges = np.unique(np.quantile(ref_col, quantiles))
        if len(edges) < 3:
            psi = 0.0
        else:
            edges[0] = -np.inf
            edges[-1] = np.inf
            ref_counts, _ = np.histogram(ref_col, bins=edges)
            cur_counts, _ = np.histogram(cur_col, bins=edges)
            ref_pct = np.clip(ref_counts / max(len(ref_col), 1), eps, None)
            cur_pct = np.clip(cur_counts / max(len(cur_col), 1), eps, None)
            psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))

        ks_stat, ks_p = ks_2samp(ref_col[:50_000], cur_col[:50_000])
        status = "stable"
        if psi >= 0.20:
            status = "significant_drift"
            significant_drift.append(fname)
        elif psi >= 0.10:
            status = "moderate_drift"
            moderate_drift.append(fname)

        per_feature.append(
            {
                "feature": fname,
                "psi": round(psi, 6),
                "ks_stat": round(float(ks_stat), 6),
                "ks_pvalue": float(f"{ks_p:.3e}"),
                "status": status,
            }
        )

    per_feature.sort(key=lambda x: x["psi"], reverse=True)
    return {
        "n_features_evaluated": len(per_feature),
        "significant_drift_count": len(significant_drift),
        "moderate_drift_count": len(moderate_drift),
        "significant_drift_features": significant_drift,
        "moderate_drift_features": moderate_drift,
        "top_drifted_features": per_feature[:10],
    }


def benchmark_onnx_vs_native(
    estimator: Any,
    X_sample: np.ndarray,
    feature_names: List[str],
    onnx_path: Path,
    task: str,
    class_names: List[str],
) -> Dict[str, Any]:
    """Export estimator to ONNX, verify parity, and benchmark native vs ORT latency at batch 1, 8, 32."""
    from onnxmltools import convert_lightgbm
    from onnxmltools.convert.common.data_types import FloatTensorType

    X32 = np.asarray(X_sample, dtype=np.float32)
    initial_types = [("float_input", FloatTensorType([None, len(feature_names)]))]
    onnx_model = convert_lightgbm(estimator, initial_types=initial_types, zipmap=False)
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = onnx_path.with_suffix(".onnx.tmp")
    tmp_path.write_bytes(onnx_model.SerializeToString())
    tmp_path.replace(onnx_path)
    onnx_sha = sha256_file(onnx_path)

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = sess.get_inputs()[0].name

    # Parity check on up to 500 rows
    X_par = X32[: min(500, len(X32))]
    native_probs = estimator.predict_proba(X_par)
    ort_out = sess.run(None, {input_name: X_par})
    ort_probs = ort_out[1]
    if isinstance(ort_probs, list):
        ort_probs = np.array([[row[c] for c in sorted(row.keys())] for row in ort_probs], dtype=np.float32)
    else:
        ort_probs = np.asarray(ort_probs, dtype=np.float32)

    max_abs_diff = float(np.max(np.abs(native_probs - ort_probs)))

    batch_benchmarks: Dict[str, Any] = {}
    for bs in (1, 8, 32):
        if len(X32) < bs:
            continue
        xb = X32[:bs]
        n_iters = 50 if bs == 1 else 30
        nat_t: List[float] = []
        ort_t: List[float] = []
        for _ in range(n_iters):
            t0 = time.perf_counter()
            estimator.predict_proba(xb)
            nat_t.append((time.perf_counter() - t0) * 1000.0)

            t1 = time.perf_counter()
            sess.run(None, {input_name: xb})
            ort_t.append((time.perf_counter() - t1) * 1000.0)

        batch_benchmarks[f"batch_{bs}"] = {
            "native_p50_ms": round(float(np.percentile(nat_t, 50)), 4),
            "native_p95_ms": round(float(np.percentile(nat_t, 95)), 4),
            "onnx_p50_ms": round(float(np.percentile(ort_t, 50)), 4),
            "onnx_p95_ms": round(float(np.percentile(ort_t, 95)), 4),
            "onnx_ms_per_row_p50": round(float(np.percentile(ort_t, 50)) / bs, 4),
        }

    return {
        "onnx_path": str(onnx_path),
        "onnx_sha256": onnx_sha,
        "max_abs_diff": float(f"{max_abs_diff:.3e}"),
        "parity_pass": bool(max_abs_diff < 1e-4),
        "latency_benchmarks": batch_benchmarks,
    }


def _load_eval_split(
    data_dict: Dict[str, Any],
    split_name: str,
    target_task: str,
    max_rows: Optional[int],
    seed: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """Load calibration or test split using the exact active_features, imputer, and label_encoder."""
    target_col = "binary_label" if target_task == "binary" else "canonical_family"
    active_features = data_dict["active_features"]
    df = _read_split_df(
        data_dict["locator"],
        split_name,
        active_features + [target_col],
        max_rows=max_rows,
        seed=seed,
    )
    X = data_dict["imputer"].transform(df[active_features].to_numpy(dtype=np.float32))
    if target_task == "binary":
        y = df[target_col].astype("int64").to_numpy()
    else:
        le = data_dict["label_encoder"]
        known_mask = df[target_col].astype(str).isin(le.classes_)
        if not known_mask.all():
            X = X[known_mask.to_numpy()]
            df = df[known_mask].reset_index(drop=True)
        y = le.transform(df[target_col].astype(str))
    return X, y


def run_phase5_7_unified(
    data_dir: Path,
    output_dir: Path,
    threads: int = 8,
    seed: int = 42,
    max_train_rows: Optional[int] = 1_500_000,
    max_eval_rows: Optional[int] = 500_000,
    replication_seeds: Optional[List[int]] = None,
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Execute unified Phase 05 + Phase 07 pipeline."""
    t_start = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)
    seeds = replication_seeds or [42, 43, 44]

    # ── 1. Prepare Binary & Multiclass Matrices ────────────────────────────────
    logger.info("Loading datasets from %s (max_train_rows=%s, max_eval_rows=%s)...", data_dir, max_train_rows, max_eval_rows)
    bin_data = prepare_training_matrices(
        data_dir, "binary", max_train_rows=max_train_rows, max_eval_rows=max_eval_rows, seed=seed
    )
    mc_data = prepare_training_matrices(
        data_dir, "multiclass", max_train_rows=max_train_rows, max_eval_rows=max_eval_rows, seed=seed
    )

    X_train = bin_data["X_train"]
    y_train_bin = bin_data["y_train"]
    X_val = bin_data["X_val"]
    y_val_bin = bin_data["y_val"]
    X_cal, y_cal_bin = _load_eval_split(bin_data, "calibration", "binary", max_eval_rows, seed)
    X_test, y_test_bin = _load_eval_split(bin_data, "test", "binary", max_eval_rows, seed)
    features = bin_data["active_features"]

    X_cal_mc, y_cal_mc = _load_eval_split(mc_data, "calibration", "multiclass", max_eval_rows, seed)
    X_test_mc, y_test_mc = _load_eval_split(mc_data, "test", "multiclass", max_eval_rows, seed)

    # ── 2. Train Champion LightGBM (Binary + Multiclass) ───────────────────────
    logger.info("Training Binary LightGBM (rows=%d, threads=%d)...", len(X_train), threads)
    bin_est = _build_estimator("lightgbm", "binary", n_classes=2, seed=seed, threads=threads, device="cpu")
    bin_est.fit(X_train, y_train_bin)

    try:
        from sklearn.frozen import FrozenEstimator
        bin_cal_est = CalibratedClassifierCV(FrozenEstimator(bin_est), method="sigmoid")
    except ImportError:
        bin_cal_est = CalibratedClassifierCV(bin_est, cv="prefit", method="sigmoid")
    bin_cal_est.fit(X_val, y_val_bin)
    val_probs_bin = bin_cal_est.predict_proba(X_val)[:, 1]
    opt_thresh, _ = select_threshold_for_fpr(y_val_bin, val_probs_bin, max_benign_fpr=0.01)

    cal_probs_bin = bin_cal_est.predict_proba(X_cal)[:, 1]
    test_probs_bin = bin_cal_est.predict_proba(X_test)[:, 1]
    bin_test_metrics = compute_binary_metrics(y_test_bin, test_probs_bin, threshold=opt_thresh)

    logger.info("Training Multiclass LightGBM (rows=%d, classes=%d)...", len(mc_data["X_train"]), len(mc_data["class_names"]))
    n_classes = len(mc_data["class_names"])
    mc_est = _build_estimator("lightgbm", "multiclass", n_classes=n_classes, seed=seed, threads=threads, device="cpu")
    mc_est.fit(mc_data["X_train"], mc_data["y_train"])

    temp_scaler = _fit_temperature_scaler(mc_est, mc_data["X_val"], mc_data["y_val"])

    cal_proba_mc = temp_scaler.predict_proba(X_cal_mc)
    test_proba_mc = temp_scaler.predict_proba(X_test_mc)
    mc_test_metrics = compute_multiclass_metrics(
        y_test_mc, np.argmax(test_proba_mc, axis=1), mc_data["class_names"]
    )

    # ── 3. Phase 05: Split Conformal Prediction ────────────────────────────────
    logger.info("Running Split Conformal Prediction (alpha=%.2f)...", alpha)
    conformal_bin = evaluate_conformal_binary(
        cal_probs_bin, y_cal_bin, test_probs_bin, y_test_bin, alpha=alpha, argmax_threshold=opt_thresh
    )
    conformal_mc = evaluate_conformal_multiclass(
        cal_proba_mc, y_cal_mc, test_proba_mc, y_test_mc, mc_data["class_names"], alpha=alpha
    )
    write_json_atomic(output_dir / "conformal_binary.json", conformal_bin)
    write_json_atomic(output_dir / "conformal_multiclass.json", conformal_mc)

    # ── 4. Phase 05: IsolationForest Unsupervised Anomaly Detection ────────────
    logger.info("Training IsolationForest on benign train subset...")
    iso_report = run_isolation_forest_anomaly(
        X_train, y_train_bin, X_test, y_test_bin, output_dir, threads=threads, seed=seed
    )

    # ── 5. Phase 05: Native TreeSHAP Attributions & Latency ────────────────────
    logger.info("Computing native LightGBM TreeSHAP attributions...")
    shap_cap = min(500, len(X_test))
    treeshap_report = compute_treeshap_attributions(bin_est, X_test[:shap_cap], features)

    # ── 6. Phase 05: PSI & KS Drift Telemetry ──────────────────────────────────
    logger.info("Computing PSI & KS drift telemetry (train vs test)...")
    drift_report = compute_drift_telemetry(X_train[: min(100_000, len(X_train))], X_test[: min(100_000, len(X_test))], features)

    # ── 7. Phase 07: ONNX Export, Parity & Latency Benchmark ───────────────────
    logger.info("Running ONNX export, parity check, and latency benchmark...")
    onnx_bin_report = benchmark_onnx_vs_native(
        bin_est, X_test[: min(1000, len(X_test))], features,
        output_dir / "champion_binary.onnx", "binary", ["Benign", "Attack"]
    )
    onnx_mc_report = benchmark_onnx_vs_native(
        mc_est, X_test_mc[: min(1000, len(X_test_mc))], mc_data["active_features"],
        output_dir / "champion_multiclass.onnx", "multiclass", mc_data["class_names"]
    )

    # ── 8. Phase 07: 3-Seed Replication (42, 43, 44) ───────────────────────────
    logger.info("Running %d-seed replication %s...", len(seeds), seeds)
    seed_runs: List[Dict[str, Any]] = []
    for s in seeds:
        sb_est = _build_estimator("lightgbm", "binary", n_classes=2, seed=s, threads=threads, device="cpu")
        sb_est.fit(X_train, y_train_bin)
        sb_probs = sb_est.predict_proba(X_test)[:, 1]
        sb_metrics = compute_binary_metrics(y_test_bin, sb_probs, threshold=opt_thresh)

        sm_est = _build_estimator("lightgbm", "multiclass", n_classes=n_classes, seed=s, threads=threads, device="cpu")
        sm_est.fit(mc_data["X_train"], mc_data["y_train"])
        sm_probs = sm_est.predict_proba(X_test_mc)
        sm_metrics = compute_multiclass_metrics(
            y_test_mc, np.argmax(sm_probs, axis=1), mc_data["class_names"]
        )

        seed_runs.append(
            {
                "seed": s,
                "binary_f1": sb_metrics["binary_f1"],
                "attack_recall": sb_metrics["attack_recall"],
                "benign_fpr": sb_metrics["benign_fpr"],
                "pr_auc": sb_metrics["pr_auc"],
                "family_macro_f1": sm_metrics["family_macro_f1"],
                "weighted_f1": sm_metrics["weighted_f1"],
            }
        )

    agg_summary = {}
    for metric_key in ("binary_f1", "attack_recall", "benign_fpr", "pr_auc", "family_macro_f1", "weighted_f1"):
        vals = [r[metric_key] for r in seed_runs]
        agg_summary[metric_key] = {
            "mean": round(float(np.mean(vals)), 6),
            "std": round(float(np.std(vals)), 6),
        }

    report = {
        "pipeline": "phase5_7_unified",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(time.perf_counter() - t_start, 3),
        "dataset_rows": {
            "train": int(len(X_train)),
            "validation": int(len(X_val)),
            "calibration": int(len(X_cal)),
            "test": int(len(X_test)),
        },
        "champion_binary_test": bin_test_metrics,
        "champion_multiclass_test": {
            "family_macro_f1": mc_test_metrics["family_macro_f1"],
            "weighted_f1": mc_test_metrics["weighted_f1"],
        },
        "phase5_conformal_binary": conformal_bin,
        "phase5_conformal_multiclass": conformal_mc,
        "phase5_isolation_forest": iso_report,
        "phase5_treeshap": treeshap_report,
        "phase5_drift_telemetry": drift_report,
        "phase7_onnx_benchmark": {
            "binary": onnx_bin_report,
            "multiclass": onnx_mc_report,
        },
        "phase7_seed_replication": {
            "seeds": seeds,
            "per_seed": seed_runs,
            "aggregate": agg_summary,
        },
    }
    write_json_atomic(output_dir / "phase5_7_unified_report.json", report)

    summary_lines = [
        "# KavachX Phase 05 & Phase 07 Unified Report",
        "",
        f"- **Elapsed:** {report['elapsed_sec']}s",
        f"- **Rows:** train={len(X_train)}, val={len(X_val)}, cal={len(X_cal)}, test={len(X_test)}",
        "",
        "## Phase 05 — Conformal Prediction (alpha=0.05)",
        f"- **Binary:** coverage={conformal_bin['empirical_coverage']}, avg_set_size={conformal_bin['avg_set_size']}, abstention={conformal_bin['abstention_rate']}",
        f"- **E4 False HIGH Reduction:** argmax_fpr={conformal_bin['ablation_e4_argmax_vs_conformal']['argmax_false_high_fpr']} -> conformal_fpr={conformal_bin['ablation_e4_argmax_vs_conformal']['conformal_false_high_fpr']} (-{conformal_bin['ablation_e4_argmax_vs_conformal']['false_high_reduction_pct']}%)",
        f"- **Multiclass:** coverage={conformal_mc['empirical_coverage']}, avg_set_size={conformal_mc['avg_set_size']}, abstention={conformal_mc['abstention_rate']}",
        "",
        "## Phase 05 — IsolationForest, TreeSHAP & Drift",
        f"- **IsolationForest:** pr_auc={iso_report['pr_auc']}, roc_auc={iso_report['roc_auc']}, benign_fpr={iso_report['benign_fpr']}, attack_det={iso_report['attack_detection_rate']}",
        f"- **TreeSHAP Latency:** p50={treeshap_report['single_row_p50_ms']}ms, p95={treeshap_report['single_row_p95_ms']}ms",
        f"- **Drift Telemetry:** significant_drift={drift_report['significant_drift_count']}, moderate_drift={drift_report['moderate_drift_count']}",
        "",
        "## Phase 07 — 3-Seed Replication & ONNX Parity",
        f"- **Binary F1 (mean±std):** {agg_summary['binary_f1']['mean']} ± {agg_summary['binary_f1']['std']}",
        f"- **Multiclass Macro F1 (mean±std):** {agg_summary['family_macro_f1']['mean']} ± {agg_summary['family_macro_f1']['std']}",
        f"- **ONNX Binary Parity:** max_abs_diff={onnx_bin_report['max_abs_diff']} (pass={onnx_bin_report['parity_pass']})",
        f"- **ONNX Multiclass Parity:** max_abs_diff={onnx_mc_report['max_abs_diff']} (pass={onnx_mc_report['parity_pass']})",
    ]
    (output_dir / "phase5_7_summary.md").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return report
