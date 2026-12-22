# KavachX — Resume & Portfolio Impact

**Audit Date:** 2026-12-22 | **Commit:** `7c358d2` | **Back to:** [00 Executive Summary](./00_EXECUTIVE_SUMMARY.md) • [04 Engineering Roadmap](./04_ENGINEERING_ROADMAP.md)

---

## 1. Role Alignment & Engineering Narrative

KavachX demonstrates strongest signal for **Backend / Full-Stack Security Engineering**, **AI / ML Systems Engineering**, and **Forward-Deployed / Infrastructure Engineering** roles when paired with the Phase 0–4 upgrades:
- **Real Problem:** Multi-tenant cyber-physical telemetry ingestion, real-time anomaly classification, and safe automated mitigation under strict latency and false-positive constraints.
- **Flagship Mapping:**
  - *Problem:* `44%` silent feature-schema drift, `19.5ms` p50 Flask dev-server overhead, and synchronous `max: 5` PG pool exhaustion under bursts.
  - *Solution:* Unified 25-feature contract + FastAPI/ONNX Runtime + TreeSHAP + Split Conformal Prediction + Redis Streams/Lua atomic sliding windows.
  - *Outcome:* Reproducible p95 latency reduction, bounded false-positive containment rate on CICIoT2023/TON_IoT, and verified burst throughput.
  - *Evidence Artifact:* `scratch/bench_ml.py` vs. post-upgrade benchmark JSON, Vitest/Pytest CI logs, and Architecture Decision Records (ADRs).

---

## 2. Verified Current Achievements (Safe to Claim Today)

*(Strict rule: Only confirmed implementation and directly measured local results; no unverified production claims.)*

- **Full-Stack Security Platform:** Built a 3-tier cyber-physical monitoring prototype (**React/Vite**, **Node.js/Express**, **Python/Flask + LightGBM**) supporting multi-sector telemetry ingestion, PostgreSQL persistence, Redis sliding-window tracking, and live SSE log streaming.
- **Authentication & Governance:** Implemented `httpOnly` cookie-based JWT authentication, OTP email verification, parameterized `pg` queries, and admin governance controls for dynamic severity thresholds, API key rotation, and sector toggles.
- **Operator Dashboard & Reporting:** Built a React/Tailwind command interface with Recharts telemetry visualizations, alert clustering, bulk mitigation dispatch, and client-side PDF dossier export (`jspdf` + `html2canvas`).
- **ML Inference Baseline:** Packaged a `MultiOutputClassifier(LGBMClassifier)` anomaly + 6-class attack classifier (`Normal`, `DDoS`, `BruteForce`, `MITM`, `Phishing`, `Ransomware`) achieving **9.77 ms** direct p50 (**85.75 req/s**) and **19.54 ms** Flask `/predict` p50 (**52.10 req/s**) in local single-process benchmarks.

---

## 3. Conditional Future Resume Bullet Templates

*(Use ONLY after implementing the corresponding phase and recording the measured result in CI/benchmarks. Never mix simulated load capacity with live production users.)*

- **ML Systems / Performance:**
  - *"Migrated LightGBM intrusion-detection inference from Flask to FastAPI + ONNX Runtime with micro-batching and schema validation, eliminating `[44%]` silent feature-default drift and cutting `/predict` p95 latency from `36.7 ms` to `[measured p95 ms]` (`[measured speedup]x` throughput on `[hardware/workload]`)."*
- **Distributed Ingestion & Reliability:**
  - *"Decoupled synchronous telemetry ingestion into a Redis Streams pipeline with atomic Lua sliding-window aggregation and BullMQ delayed mitigation jobs, sustaining `[verified req/s]` burst traffic with `0%` 5xx errors and `100%` job recovery across simulated process restarts."*
- **Security Engineering:**
  - *"Remediated critical multi-tenant authorization gaps by enforcing RBAC, sector-scoped IDOR checks, hashed `X-API-Key` ingestion auth, and PostgreSQL RLS policies, achieving `100%` pass rate across `[N]` automated cross-tenant security integration tests."*
- **AI Research / Explainability:**
  - *"Integrated TreeSHAP feature attributions and Split Conformal Prediction ($\alpha = 0.05$) over LightGBM, achieving `[measured coverage %]` empirical coverage and reducing false-positive high-severity mitigations by `[measured %]` on held-out CICIoT2023/TON_IoT attack variants."*

---

## 4. Evidence Collection Plan

Retain the following artifacts in the repository (`benchmarks/`, `docs/adr/`, `.github/workflows/`) as each phase lands:
1. **Benchmark Scripts & Raw JSON:** Before/after runs of ML latency (`bench_ml.py`), k6/Autocannon ingestion load tests, and Vite bundle analyzer output.
2. **Automated Test Reports:** Supertest/Vitest security & IDOR suite, Pytest ML schema/edge-case suite, and Playwright E2E smoke tests.
3. **Architecture Decision Records (ADRs):** Short Markdown ADRs documenting *why* Redis Streams + Lua + ONNX + Conformal Prediction were chosen over heavier alternatives.
4. **Experiment Notebooks:** Reproducible CICIoT2023 / TON_IoT evaluation notebook with confusion matrices, calibration curves, and ablation tables.
