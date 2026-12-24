"""ONNX exporter and parity verifier for Phase 02 calibrated LightGBM champion artifacts."""

import argparse
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

import joblib
import numpy as np

from kavachx_ml.manifest import sha256_file, write_json_atomic

logger = logging.getLogger("kavachx_ml.export_onnx")


def _extract_lightgbm_and_calibrator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Extract raw LGBMClassifier + post-hoc calibration parameters (sigmoid A/B or temperature T)."""
    cal_model = bundle["model"]
    cal_meta: Dict[str, Any] = {"type": "none"}

    # Case 1: TemperatureScaledModel (from kavachx_ml.training)
    if hasattr(cal_model, "base_estimator") and hasattr(cal_model, "temperature"):
        base_est = cal_model.base_estimator
        cal_meta = {"type": "temperature", "temperature": float(cal_model.temperature)}
    # Case 2: sklearn CalibratedClassifierCV
    elif hasattr(cal_model, "calibrated_classifiers_") and len(cal_model.calibrated_classifiers_) > 0:
        cc = cal_model.calibrated_classifiers_[0]
        base_est = cc.estimator
        calibrators = []
        for cal in cc.calibrators:
            if hasattr(cal, "a_") and hasattr(cal, "b_"):
                calibrators.append({"a": float(cal.a_), "b": float(cal.b_)})
            else:
                calibrators.append(None)
        if all(c is not None for c in calibrators):
            cal_meta = {"type": "sigmoid", "calibrators": calibrators}
        else:
            cal_meta = {"type": "native_only"}
    else:
        base_est = cal_model

    return {"base_estimator": base_est, "calibration": cal_meta}


def apply_posthoc_calibration(raw_probs: np.ndarray, cal_meta: Dict[str, Any]) -> np.ndarray:
    """Apply extracted post-hoc calibration to raw LightGBM probabilities."""
    ctype = cal_meta.get("type", "none")
    if ctype == "temperature":
        T = float(cal_meta["temperature"])
        p = np.clip(raw_probs, 1e-12, 1.0)
        logits = np.log(p) / T
        logits -= np.max(logits, axis=1, keepdims=True)
        exp_l = np.exp(logits)
        return exp_l / np.sum(exp_l, axis=1, keepdims=True)
    if ctype == "sigmoid":
        cals = cal_meta["calibrators"]
        if raw_probs.shape[1] == 2 and len(cals) == 1:
            a, b = cals[0]["a"], cals[0]["b"]
            # sklearn CalibratedClassifierCV passes decision_function (log-odds) to _SigmoidCalibration
            p_raw = np.clip(raw_probs[:, 1], 1e-12, 1.0 - 1e-12)
            f = np.log(p_raw / (1.0 - p_raw))
            p1 = 1.0 / (1.0 + np.exp(a * f + b))
            p0 = 1.0 - p1
            return np.column_stack([p0, p1])
    return raw_probs


def export_bundle_to_onnx(
    joblib_path: Path,
    onnx_out_path: Path,
    n_test_samples: int = 32,
    atol: float = 1e-4,
) -> Dict[str, Any]:
    """Export LightGBM champion bundle to ONNX and verify probability parity against native joblib."""
    import onnxruntime as ort
    from onnxmltools import convert_lightgbm
    from onnxmltools.convert.common.data_types import FloatTensorType

    bundle = joblib.load(joblib_path)
    extracted = _extract_lightgbm_and_calibrator(bundle)
    base_est = extracted["base_estimator"]
    cal_meta = extracted["calibration"]
    active_features: List[str] = bundle["active_features"]
    imputer = bundle["imputer"]

    if cal_meta["type"] == "native_only":
        raise ValueError("Isotonic/non-parametric calibrator cannot be exported to pure ONNX; use native fallback.")

    initial_types = [("float_input", FloatTensorType([None, len(active_features)]))]
    onnx_model = convert_lightgbm(base_est, initial_types=initial_types, zipmap=False)

    onnx_out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = onnx_out_path.with_suffix(".onnx.tmp")
    tmp_path.write_bytes(onnx_model.SerializeToString())
    tmp_path.replace(onnx_out_path)

    # Verify parity on synthetic samples around train medians
    medians = np.nan_to_num(imputer.statistics_, nan=0.0).astype(np.float32)
    rng = np.random.default_rng(42)
    X_test = np.tile(medians, (n_test_samples, 1)) + rng.normal(0.0, 1.0, size=(n_test_samples, len(active_features))).astype(np.float32)

    native_probs = bundle["model"].predict_proba(X_test)

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    sess = ort.InferenceSession(str(onnx_out_path), opts, providers=["CPUExecutionProvider"])
    input_name = sess.get_inputs()[0].name
    ort_out = sess.run(None, {input_name: X_test})
    # onnxmltools zipmap=False outputs [labels, probabilities]
    raw_ort_probs = np.asarray(ort_out[1], dtype=np.float64)
    cal_ort_probs = apply_posthoc_calibration(raw_ort_probs, cal_meta)

    max_diff = float(np.max(np.abs(native_probs - cal_ort_probs)))
    if max_diff > atol:
        raise AssertionError(f"ONNX parity check failed: max_abs_diff={max_diff:.6f} > atol={atol}")

    return {
        "onnx_path": onnx_out_path.name,
        "onnx_sha256": sha256_file(onnx_out_path),
        "onnx_bytes": onnx_out_path.stat().st_size,
        "calibration": cal_meta,
        "imputer_medians": medians.tolist(),
        "active_features": active_features,
        "class_names": bundle["class_names"],
        "threshold": float(bundle.get("threshold", 0.5)),
        "parity_max_abs_diff": round(max_diff, 8),
        "parity_passed": True,
    }


def export_all_v2(model_dir: Path) -> Dict[str, Any]:
    """Export both binary and multiclass Phase 02 champions and write model_manifest.json."""
    manifest: Dict[str, Any] = {"schema_version": "2.0.0", "models": {}}

    for task in ("binary", "multiclass"):
        jb_path = model_dir / f"champion_{task}_calibrated.joblib"
        if not jb_path.exists():
            logger.warning("Skipping %s: %s not found", task, jb_path)
            continue
        onnx_path = model_dir / f"champion_{task}.onnx"
        info = export_bundle_to_onnx(jb_path, onnx_path)
        info["joblib_path"] = jb_path.name
        info["joblib_sha256"] = sha256_file(jb_path)
        manifest["models"][task] = info

    write_json_atomic(model_dir / "model_manifest.json", manifest)
    return manifest


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Export Phase 02 calibrated LightGBM models to ONNX")
    parser.add_argument("--model-dir", default="ML/model/v2", help="Directory containing champion_*_calibrated.joblib")
    args = parser.parse_args()
    res = export_all_v2(Path(args.model_dir))
    logger.info("Exported %d model(s) to %s", len(res["models"]), args.model_dir)
    for task, info in res["models"].items():
        logger.info("  %s: max_abs_diff=%.2e | sha256=%s", task, info["parity_max_abs_diff"], info["onnx_sha256"][:16])


if __name__ == "__main__":
    main()
