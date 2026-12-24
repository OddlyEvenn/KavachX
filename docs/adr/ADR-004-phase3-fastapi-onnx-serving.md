# ADR-004: Phase 03 FastAPI Production Serving, ONNX Export & Real Telemetry

- **Status:** Accepted
- **Date:** 2026-12-24
- **Phase:** Phase 03 — Production ML Serving and Real Telemetry

## Context
Legacy `ML/app.py` ran on Flask's development server, emitted per-request `UserWarning`s, and served an outdated 25-feature bundle. Phase 02 produced calibrated `LightGBM` binary (`CalibratedClassifierCV` sigmoid) and multiclass (`TemperatureScaledModel`) champions over 27 canonical network features.

## Decisions
1. **FastAPI + Uvicorn Serving (`ML/serving/app_v2.py`):** Exposes `/healthz`, `/readyz` (`503` when unready), `/v2/predict`, and `/v2/predict/batch` (bounded micro-batch `<= 128`, bounded async concurrency `<= 16`), with strict Pydantic/contract validation (`422` missing required, `400` invalid/non-finite).
2. **ONNX Export with Native Fallback (`ML/kavachx_ml/export_onnx.py`):** Converts both `LGBMClassifier` models via `onnxmltools` (`zipmap=False`) and applies exact log-odds sigmoid (`binary`, `max_abs_diff = 6.00e-08`) and temperature scaling (`multiclass`, `max_abs_diff = 1.00e-07`) post-hoc, retaining SHA-256-verified `.joblib` fallback.
3. **Real Telemetry Adapters (`ML/kavachx_ml/telemetry.py`):** Maps Zeek `conn.log` and Suricata `eve.json` flow records directly into canonical `network` features without fabricating unavailable fields.
4. **Backend Integration (`backend/src/utils/mlClient.js`):** Supports `ML_API_VERSION=v2` and records `model_version` and `runtime` in `alerts.metadata` while preserving explicit degraded handling on `422`/`503`.
