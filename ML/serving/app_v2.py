"""KavachX V2 FastAPI Production Serving Engine (ONNX Runtime + Native Joblib Fallback)."""

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from core.engine import get_recommended_action, get_severity_label
from kavachx_ml.contracts import load_contracts, validate_feature_payload
from kavachx_ml.export_onnx import apply_posthoc_calibration
from kavachx_ml.manifest import sha256_file

logger = logging.getLogger("kavachx_serving_v2")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s - %(message)s")

MAX_BATCH_SIZE = int(os.environ.get("KAVACHX_MAX_BATCH", "128"))
MAX_CONCURRENCY = int(os.environ.get("KAVACHX_MAX_CONCURRENCY", "16"))
PREFER_ONNX = os.environ.get("KAVACHX_PREFER_ONNX", "true").lower() == "true"
MODEL_DIR = Path(os.environ.get("KAVACHX_MODEL_DIR", str(Path(__file__).resolve().parent.parent / "model" / "v2")))


class BatchPredictRequest(BaseModel):
    flows: List[Dict[str, Any]] = Field(..., min_length=1, max_length=MAX_BATCH_SIZE)


class PredictionItem(BaseModel):
    model_version: str
    runtime: str
    attack_detected: bool
    attack_probability: float
    attack_type: str
    confidence_score: float
    severity_score: str
    risk_score: float
    recommended_action: str


class BatchPredictResponse(BaseModel):
    count: int
    model_version: str
    runtime: str
    predictions: List[PredictionItem]


class ModelRegistryV2:
    """Loads trusted Phase 02 ONNX or native joblib models and executes bounded-thread inference."""

    def __init__(self, model_dir: Path, prefer_onnx: bool = True):
        self.model_dir = model_dir
        self.prefer_onnx = prefer_onnx
        self.ready = False
        self.runtime = "unloaded"
        self.model_version = "2.0.0"
        self.feature_contract, _ = load_contracts()
        self.binary: Optional[Dict[str, Any]] = None
        self.multiclass: Optional[Dict[str, Any]] = None
        self.load()

    def load(self) -> None:
        manifest_path = self.model_dir / "model_manifest.json"
        if not manifest_path.exists():
            logger.warning("Model manifest missing at %s; service will return 503 on /readyz.", manifest_path)
            self.ready = False
            return

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.model_version = manifest.get("schema_version", "2.0.0")
        models_meta = manifest.get("models", {})
        if "binary" not in models_meta or "multiclass" not in models_meta:
            logger.error("Manifest missing binary or multiclass entry.")
            self.ready = False
            return

        if self.prefer_onnx:
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = int(os.environ.get("KAVACHX_ORT_THREADS", "2"))
                opts.inter_op_num_threads = 1
                self.binary = self._load_onnx_task(models_meta["binary"], ort, opts)
                self.multiclass = self._load_onnx_task(models_meta["multiclass"], ort, opts)
                self.runtime = "onnx"
                self.ready = True
                logger.info("Loaded V2 ONNX models from %s", self.model_dir)
                return
            except Exception as exc:
                logger.warning("ONNX load failed (%s); falling back to native joblib.", exc)

        # Native joblib fallback with SHA-256 verification
        self.binary = self._load_native_task(models_meta["binary"])
        self.multiclass = self._load_native_task(models_meta["multiclass"])
        self.runtime = "native"
        self.ready = True
        logger.info("Loaded V2 native joblib models from %s", self.model_dir)

    def _load_onnx_task(self, meta: Dict[str, Any], ort, opts) -> Dict[str, Any]:
        onnx_path = self.model_dir / meta["onnx_path"]
        actual_sha = sha256_file(onnx_path)
        if actual_sha != meta["onnx_sha256"]:
            raise ValueError(f"Checksum mismatch for {onnx_path}")
        sess = ort.InferenceSession(str(onnx_path), opts, providers=["CPUExecutionProvider"])
        return {
            "session": sess,
            "input_name": sess.get_inputs()[0].name,
            "calibration": meta["calibration"],
            "medians": np.asarray(meta["imputer_medians"], dtype=np.float32),
            "active_features": meta["active_features"],
            "class_names": meta["class_names"],
            "threshold": float(meta.get("threshold", 0.5)),
        }

    def _load_native_task(self, meta: Dict[str, Any]) -> Dict[str, Any]:
        jb_path = self.model_dir / meta["joblib_path"]
        actual_sha = sha256_file(jb_path)
        if actual_sha != meta["joblib_sha256"]:
            raise ValueError(f"Checksum mismatch for {jb_path}")
        bundle = joblib.load(jb_path)
        return {
            "bundle": bundle,
            "medians": np.nan_to_num(bundle["imputer"].statistics_, nan=0.0).astype(np.float32),
            "active_features": bundle["active_features"],
            "class_names": bundle["class_names"],
            "threshold": float(bundle.get("threshold", 0.5)),
        }

    def _vectorize(self, flows: List[Dict[str, Any]], active_features: List[str], medians: np.ndarray) -> np.ndarray:
        mat = np.empty((len(flows), len(active_features)), dtype=np.float32)
        for i, row in enumerate(flows):
            for j, fname in enumerate(active_features):
                val = row.get(fname)
                mat[i, j] = medians[j] if val is None else float(val)
        return mat

    def predict_batch(self, flows: List[Dict[str, Any]]) -> List[PredictionItem]:
        if not self.ready or self.binary is None or self.multiclass is None:
            raise HTTPException(status_code=503, detail="Models are not loaded")

        validated_flows: List[Dict[str, Any]] = []
        for idx, raw in enumerate(flows):
            res = validate_feature_payload(raw, track="network", feature_contract=self.feature_contract)
            if not res["valid"]:
                status = 422 if res["error_type"] == "missing_required" else 400
                raise HTTPException(
                    status_code=status,
                    detail={"index": idx, "error_type": res["error_type"], "message": res["message"]},
                )
            validated_flows.append(res["normalized"])

        X_bin = self._vectorize(validated_flows, self.binary["active_features"], self.binary["medians"])
        X_mul = self._vectorize(validated_flows, self.multiclass["active_features"], self.multiclass["medians"])

        if self.runtime == "onnx":
            bin_raw = self.binary["session"].run(None, {self.binary["input_name"]: X_bin})[1]
            bin_probs = apply_posthoc_calibration(np.asarray(bin_raw, dtype=np.float64), self.binary["calibration"])
            mul_raw = self.multiclass["session"].run(None, {self.multiclass["input_name"]: X_mul})[1]
            mul_probs = apply_posthoc_calibration(np.asarray(mul_raw, dtype=np.float64), self.multiclass["calibration"])
        else:
            bin_probs = self.binary["bundle"]["model"].predict_proba(X_bin)
            mul_probs = self.multiclass["bundle"]["model"].predict_proba(X_mul)

        thresh = self.binary["threshold"]
        class_names = self.multiclass["class_names"]
        items: List[PredictionItem] = []

        for i in range(len(validated_flows)):
            atk_prob = float(bin_probs[i, 1])
            detected = atk_prob >= thresh
            mul_idx = int(np.argmax(mul_probs[i]))
            mul_conf = float(mul_probs[i, mul_idx])
            atk_type = class_names[mul_idx] if detected else "Normal"
            if detected and atk_type == "Benign":
                atk_type = "Attack_Unclassified"

            if not detected:
                risk = 0.0
                severity = "None"
                action = "Monitor"
            else:
                risk = round(min(100.0, max(0.0, (atk_prob * 0.7 + mul_conf * 0.3) * 100.0)), 2)
                severity = get_severity_label(risk)
                action = get_recommended_action(atk_type, severity)

            items.append(
                PredictionItem(
                    model_version=self.model_version,
                    runtime=self.runtime,
                    attack_detected=detected,
                    attack_probability=round(atk_prob, 6),
                    attack_type=atk_type,
                    confidence_score=round(mul_conf if detected else (1.0 - atk_prob), 6),
                    severity_score=severity,
                    risk_score=risk,
                    recommended_action=action,
                )
            )
        return items


registry = ModelRegistryV2(MODEL_DIR, prefer_onnx=PREFER_ONNX)
_concurrency_sem = asyncio.Semaphore(MAX_CONCURRENCY)

app = FastAPI(title="KavachX V2 Cognitive Serving API", version="2.0.0")


@app.get("/healthz")
def healthz():
    return {"status": "alive", "version": "2.0.0"}


@app.get("/readyz")
def readyz():
    if not registry.ready:
        raise HTTPException(status_code=503, detail={"status": "not_ready", "runtime": registry.runtime})
    return {"status": "ready", "runtime": registry.runtime, "model_version": registry.model_version}


@app.post("/v2/predict", response_model=PredictionItem)
async def predict_single(flow: Dict[str, Any]):
    async with _concurrency_sem:
        return registry.predict_batch([flow])[0]


@app.post("/v2/predict/batch", response_model=BatchPredictResponse)
async def predict_batch(req: BatchPredictRequest):
    async with _concurrency_sem:
        preds = registry.predict_batch(req.flows)
        return BatchPredictResponse(
            count=len(preds),
            model_version=registry.model_version,
            runtime=registry.runtime,
            predictions=preds,
        )
