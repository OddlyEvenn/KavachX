# KavachX — Metrics, Baselines & Benchmarks

**Audit Date:** 2026-12-22 | **Commit:** `7c358d2` | **Working Tree:** `M backend/package-lock.json`, `?? ML/venv/`, `?? Universal_Project_Audit_and_Innovation_Prompt.md`  
**Back to:** [00 Executive Summary](./00_EXECUTIVE_SUMMARY.md) • [01 Codebase Audit](./01_CODEBASE_AUDIT.md)

---

## 1. Measurement Environment & Tools

- **OS:** Windows (local workstation)
- **Python:** `3.12.1` (`ML/venv` with `scikit-learn 1.10.0`, `lightgbm 4.7.0`, `flask 3.1.3`, `numpy 2.5.5`, `joblib 1.6.0`)
- **Node.js / npm:** `v22.16.0` / `11.9.0`
- **External Services Status:** No PostgreSQL/Supabase, Redis, or Brevo credentials configured in `.env`. Therefore, live backend HTTP, DB query, and Redis sliding-window metrics are **NOT MEASURED** (documented below with reproducible experiment plans).

---

## 2. Measured Baselines vs. Unmeasured Metrics

| Component | Metric | Baseline (Measured) | Measurement Method / Workload | Target | Acceptance Threshold |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **ML Engine** | Model bundle cold load | **4.2793 s** | `load_bundle("ML/model/cybersecurity_model.pkl")` (1 load, 4 `InconsistentVersionWarning`s) | `< 1.0 s` | `<= 1.5 s`, 0 warnings |
| **ML Engine** | Direct inference latency (p50 / p95 / p99) | **9.773 / 21.900 / 35.688 ms** (mean `11.661 ms`, stdev `6.202 ms`) | `scratch/bench_ml.py`: 50 warmup + 500 iters, synthetic 36-key payload | `< 3.0 / 6.0 / 10.0 ms` | `p95 <= 8.0 ms` (single `predict_proba` + ORT/no `UserWarning`) |
| **ML Engine** | Direct inference throughput | **85.75 req/s** | Same 500-iter direct Python loop | `>= 300 req/s` (single worker) | `>= 250 req/s` |
| **ML Engine** | Flask `test_client` `/predict` latency (p50 / p95 / p99) | **19.537 / 36.705 / 58.935 ms** (mean `19.196 ms`, stdev `9.555 ms`) | `scratch/bench_ml.py`: 20 warmup + 200 iters via `app.test_client()` | `< 6.0 / 12.0 / 20.0 ms` | `p95 <= 15.0 ms` |
| **ML Engine** | Flask `test_client` `/predict` throughput | **52.10 req/s** | Same 200-iter Flask `test_client` loop | `>= 150 req/s` | `>= 120 req/s` |
| **ML Engine** | Active feature coverage at inference | **14 / 25 (56%)** (11 features silently `0`) | Inspected `BUNDLE["feature_cols"]` vs `processor.py` | **25 / 25 (100%)** | `100%` schema-validated features |
| **ML Quality** | Macro F1 / Recall / Calibration (ECE) on real IDS data | **NOT MEASURED** | No training/eval dataset or test script in repo | Macro F1 `>= 0.90`, ECE `<= 0.05` | Measured on held-out CICIoT2023/TON_IoT split |
| **Frontend** | Production build time | **10.54 s** | `cd frontend; npm run build` (`vite 5.4.21`, 2,576 modules) | `< 10 s` | `<= 12 s` |
| **Frontend** | Main JS bundle size (raw / gzip) | **1,376.32 kB / 392.58 kB** | Vite build output (`dist/assets/index-DMCVUHAl.js`) | `< 500 kB` raw per chunk | Code-split routes + Recharts/jsPDF lazy chunks |
| **Security** | Dependency vulnerabilities (`npm audit`) | **13 backend / 23 frontend** | `npm audit --json` (1+2 critical, 8+11 high) | `0` critical/high | `0` critical, `<= 2` high (with documented exceptions) |
| **Backend** | `POST /api/events/ingest` p50 / p95 / p99 & req/s | **NOT MEASURED** | Requires live Postgres + Redis + ML API | `p95 <= 25 ms` (async queue ACK) | `0%` 5xx at 200 req/s burst |
| **Backend** | `GET /api/alerts` latency at 10k / 100k rows | **NOT MEASURED** | Currently unbounded `SELECT * FROM alerts` | `p95 <= 30 ms` (keyset pagination) | `<= 50 ms` at 100k rows |
| **Reliability** | Auto-resolve survival across restart | **0% (by code inspection)** | Volatile `setTimeout` in `alert.service.js:61-65` | **100%** (Redis/BullMQ delayed jobs) | `100%` recovery after SIGKILL |

---

## 3. Raw Benchmark Evidence & Observations

### ML Benchmark (`scratch/bench_ml.py`)
- **Command:** `.\ML\venv\Scripts\python.exe C:\Users\evanc\.gemini\antigravity\brain\dc5efc43-c058-40df-b62a-516d82bb0ca5\scratch\bench_ml.py`
- **Key Measured Observations:**
  1. `load_bundle()` took `4.2793 s` and emitted 4 `InconsistentVersionWarning`s (`scikit-learn` `1.8.0` -> `1.10.0`).
  2. `StandardScaler` emitted `UserWarning: X does not have valid feature names` on **every single prediction** (`700+` stderr warnings during the benchmark), inflating Flask/direct tail latency.
  3. Flask `test_client` added `+9.764 ms` p50 overhead (`9.773 ms` -> `19.537 ms`, cutting throughput from `85.75` to `52.10 req/s`) due to per-request logging, `UserWarning` stderr I/O, and Flask request parsing.
  4. Sample prediction on synthetic DDoS-like payload returned `attack_type: "Phishing"`, `risk_score: 81.8`, `severity_score: "High"` — illustrating how 11 missing features defaulting to `0` distort class predictions.

---

## 4. Controlled Experiment Plans (For Unmeasured Opportunities)

### Experiment E1: Single-Pass `predict_proba` + Feature-Name Alignment + ONNX Runtime
- **Hypothesis:** Eliminating duplicate `.predict()` calls, removing per-request `UserWarning`s, and exporting `LGBMClassifier` to ONNX Runtime (`CPUExecutionProvider`, `intra_op_num_threads=1`) will reduce `/predict` p95 latency by `>= 50%` and increase single-worker throughput by `>= 2x` with identical (`< 1e-5` delta) class probabilities.
- **Baseline:** Current `ML/app.py` Flask `test_client` (`p95 = 36.705 ms`, `52.10 req/s`).
- **Independent Variables:** (1) Current `app.py`, (2) Single `predict_proba` + DataFrame/stripped scaler, (3) FastAPI/Uvicorn + ONNX Runtime (`n_jobs=1`).
- **Workload & Sample Size:** 100 warmup + 2,000 requests (single-row and batch=32) using 25-feature synthetic + CICIoT2023 vectors.
- **Confounders:** CPU frequency scaling, background OS tasks, Python GC pauses (run with fixed thread affinity and 3 repetitions).
- **Success Criteria:** `p95 <= 15 ms` for single-row HTTP, max probability diff `<= 1e-5`.

### Experiment E2: Async Redis Streams Ingestion vs. Synchronous Express Pipeline
- **Hypothesis:** Decoupling `POST /api/events/ingest` into an immediate Redis Stream `XADD` + worker pool will reduce ingestion HTTP p95 latency under 200 req/s burst traffic and prevent `max: 5` PG pool exhaustion.
- **Baseline:** Current synchronous `events.controller.js` + `eventProcessor.service.js` under local Docker Postgres + Redis.
- **Evaluation Metrics:** Ingestion HTTP p50/p95/p99, error rate (HTTP 5xx/timeouts), end-to-end event-to-alert lag, PG pool wait count.
- **Success Criteria:** `0%` failed requests at 200 req/s for 60s; ingestion HTTP `p95 <= 25 ms`.

### Experiment E3: Split Conformal Prediction on CICIoT2023 / TON_IoT
- **Hypothesis:** Replacing `engine.py` ad-hoc `fp_prob` (`(1 - confidence) * 0.6 + prob_normal * 0.4`) with Split Conformal Prediction ($\alpha = 0.05$) calibrated on held-out flows will achieve empirical coverage $\ge 94\%$ and reduce false-positive `HIGH` alerts on unseen attack variants compared to raw LightGBM argmax.
- **Confounders:** Temporal distribution shift between training and calibration splits (must use chronological split).
