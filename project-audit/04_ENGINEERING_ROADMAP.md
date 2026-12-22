# KavachX — Engineering Roadmap & Prioritization

**Audit Date:** 2026-12-22 | **Commit:** `7c358d2` | **Back to:** [00 Executive Summary](./00_EXECUTIVE_SUMMARY.md) • [01 Codebase Audit](./01_CODEBASE_AUDIT.md)

---

## 1. Weighted Opportunity Scoring

Weights: **User Impact (25%)**, **Engineering Depth (20%)**, **Measurable Value (20%)**, **Domain Differentiation (15%)**, **Feasibility (10%)**, **Resume Relevance (10%)**.  
*(Note: Critical security, correctness, and data-loss fixes in Phase 0–1 override opportunity ranking and must ship first.)*

| ID | Opportunity | Impact (25%) | Depth (20%) | Value (20%) | Diff (15%) | Feas (10%) | Resume (10%) | Weighted Score | Effort |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **O1** | Schema-Unified 25-Feature Pipeline + Single-Pass ML | 5 | 3 | 5 | 3 | 5 | 4 | **4.20** | S |
| **O2** | Atomic Redis Lua Window + Enforced Staged Mitigation | 5 | 5 | 4 | 4 | 4 | 5 | **4.55** | M |
| **O3** | Async Redis Streams Ingestion + Keyset Alert SSE | 4 | 5 | 5 | 3 | 4 | 5 | **4.35** | M |
| **O4** | FastAPI + ONNX Runtime + TreeSHAP Explanations | 4 | 5 | 5 | 4 | 3 | 5 | **4.40** | L |
| **O5** | Sector-Safe Containment Policy Engine | 4 | 4 | 4 | 5 | 3 | 4 | **4.05** | L |
| **O6** | Split Conformal Prediction + Drift Telemetry | 3 | 5 | 4 | 5 | 3 | 5 | **4.10** | L-XL |

---

## 2. Proposed Target Architecture

```mermaid
flowchart LR
    Sensor["AstraX / Edge Sensors"] -->|"X-API-Key + JSON"| Edge["Express Gateway + Rate Limit + Blocklist"]
    Edge -->|"202 Accepted (XADD)"| Stream["Redis Streams + Lua Window"]
    Stream --> Worker["Ingestion Worker Pool"]
    Worker -->|"Batch <= 32"| ML["FastAPI + ONNX Runtime + TreeSHAP + Conformal"]
    ML -->|"Class + Risk + Conformal Set + Top-3 SHAP"| Worker
    Worker -->|"Bulk INSERT + Outbox"| PG[("Postgres + Indexes + Strict RLS")]
    Worker -->|"Delayed Jobs"| Queue["BullMQ (Auto-Resolve / Escalate)"]
    Worker -->|"SSE Alert Stream"| UI["React Hub (Code-Split + Cursor Pagination)"]
```

**Current vs. Proposed Tradeoffs:**
- *Sync HTTP vs. Redis Streams:* Adds eventual consistency (sub-second ingestion-to-alert lag) in exchange for `0` PG pool exhaustion and resilient burst absorption.
- *`joblib` Pickle + Flask vs. ONNX + FastAPI:* Eliminates `sklearn` version-drift crashes and halves inference latency, at the cost of a clean model export step in CI.

---

## 3. Dependency-Aware Phased Roadmap

### Phase 0: Baseline Measurement & Urgent Verified Fixes (Effort: S, ~2–3 days)
- **Deliverables:**
  1. Remove `'supersecret'` JWT fallback (`auth.middleware.js:11`, `auth.controller.js:103`); fail fast if `JWT_SECRET` missing.
  2. Lock `POST /api/auth/register` to default role (`ANALYST`); remove caller-supplied `role` (`auth.controller.js:8`).
  3. Enforce `is_active` check on login (`auth.controller.js:97`) and `crypto.randomInt` for OTP (`line 12`).
  4. Fix `VerifyOTP.jsx:29` → `ResetPassword.jsx:14` token/OTP handoff.
  5. Fix `ML/app.py` double `.predict()` + `.predict_proba()`, `Normal` traffic `"Medium"` bug (`engine.py:24`), and `/health` returning `503` when `BUNDLE is None`.
- **Acceptance Criteria:** Automated security & ML unit tests pass; `0` `UserWarning`s during `bench_ml.py`.
- **Rollback:** Git revert commit; no schema changes required.

### Phase 1: Security, Authorization & Data Integrity Foundations (Effort: M, ~4–5 days)
- **Prerequisites:** Phase 0.
- **Deliverables:**
  1. Enforce `roleMiddleware` + `req.user.sector` scoping on `GET/PATCH /api/alerts/:id`, `/api/responses/*`, and `/api/dashboard/send-dossier` (compute dossier server-side + HTML-escape).
  2. Enforce hashed `api_keys` (`X-API-Key`) + `ip: remoteIp` precedence on `/api/events/ingest`; gate `/api/simulator/logs` behind `isAdmin`.
  3. Fix `my.sql` RLS policies (remove `USING (true)`, enable RLS on governance tables) and add DB indexes (`events(sector, created_at)`, `alerts(status, sector, created_at)`, `otp_verifications(email)`).
  4. Add Redis-backed rate limiting on `/api/auth/*`, Zod request validation, and `401` interceptor in `axiosInstance.js`.
- **Acceptance Criteria:** Cross-sector IDOR integration tests return `403`; unauthenticated `/events/ingest` returns `401`; `npm audit fix` resolves critical/high where non-breaking.

### Phase 2: Architecture, Scalability & Reliability (Effort: M-L, ~1 week)
- **Prerequisites:** Phase 1 + Docker Compose local Postgres/Redis test harness.
- **Deliverables:**
  1. Unify 25-feature contract across `ML/core/processor.py`, `eventProcessor.service.js`, and `backend/scripts/*.js`.
  2. Replace 3-call Redis window with atomic Lua script (per-IP + per-sector + `ZCOUNT`/HyperLogLog); enforce `security:blocked_ips` middleware.
  3. Decouple `POST /api/events/ingest` via Redis Streams + worker pool; replace `setTimeout` auto-resolve with BullMQ delayed jobs; use `SELECT ... FOR UPDATE` / JSONB `||` for alert metadata.
  4. Switch `Alerts.jsx` from 2s `SELECT *` polling to cursor pagination + SSE alert push; fix `AstraXfront.jsx` & `Landing.jsx` unmount leaks; code-split `frontend` (`React.lazy`).
- **Acceptance Criteria:** E2E load test sustains `200 req/s` burst with `0%` 5xx; auto-resolve survives `SIGKILL`; main JS chunk `< 500 kB`.

### Phase 3: High-Value Advanced Capabilities (Effort: L, ~1–2 weeks)
- **Prerequisites:** Phase 2.
- **Deliverables:** FastAPI + Uvicorn + ONNX Runtime inference service with micro-batching and TreeSHAP top-3 attributions persisted to `alerts.explanation`; sector-safe containment policy engine with blast-radius guardrails.

### Phase 4: Domain Innovation & Controlled Experiments (Effort: L, ~1–2 weeks)
- **Prerequisites:** Phase 3.
- **Deliverables:** Split Conformal Prediction ($\alpha = 0.05$) calibrated on CICIoT2023 / TON_IoT, drift telemetry (PSI), and reproducible experiment notebooks.

### Phase 5: Validation, Deployment Readiness & Portfolio Evidence (Effort: S-M, ~3–4 days)
- **Deliverables:** GitHub Actions CI (lint, unit/integration tests, `npm audit`, `vite build`, ML pytest), Docker Compose for 3-tier local/staging, and benchmark comparison report.

---

## 4. What NOT to Build (and Why)

1. **Do NOT add Kubernetes / microservices split** beyond the existing 3 services — operational overhead with zero user value at current scale.
2. **Do NOT train or serve TensorFlow/deep learning models** (`tensorflow` in `ML/requirements.txt` is unused) — tabular flow/telemetry data is faster and more accurate with LightGBM + ONNX.
3. **Do NOT build custom Slack/SMS integrations before fixing auth/ingestion** — `settings_notifications.slack_webhook` is low-priority compared to core security and pipeline integrity.

---

## 5. Top Recommendations & First-Week Plan

- **Top 3 Next Tasks:** (1) Phase 0 auth/JWT/role lockdown, (2) 25-feature ML schema alignment + single-pass inference, (3) Atomic Redis Lua window + `security:blocked_ips` enforcement.
- **Flagship Enhancement:** **ONNX Runtime + TreeSHAP + Conformal Prediction Pipeline** with atomic Redis Streams ingestion.
- **Best First Experiment:** **Experiment E1** (single `predict_proba` + DataFrame + ONNX Runtime latency/throughput benchmark against the `19.537 ms` Flask baseline).
- **First-Week Execution Plan (assuming 1 engineer, ~25–30 hrs):**
  - *Days 1–2:* Execute Phase 0 fixes + write Vitest/Supertest & Pytest regression tests.
  - *Days 3–5:* Execute Phase 1 (RBAC/IDOR, API key auth, DB indexes, RLS hardening, `axios` 401 interceptor) + spin up Docker Postgres/Redis to record baseline backend E2E latency.
- **30 / 60 / 90-Day Conditional Roadmap (part-time ~15–20 hrs/wk):**
  - *30 Days:* Complete Phases 0–2 (hardened, async, paginated, tested 3-tier platform with measured load baselines).
  - *60 Days:* Complete Phase 3 (ONNX + FastAPI + TreeSHAP + sector-safe containment).
  - *90 Days:* Complete Phases 4–5 (CICIoT2023/TON_IoT Conformal Prediction evaluation, CI/CD, and published benchmark case study).
