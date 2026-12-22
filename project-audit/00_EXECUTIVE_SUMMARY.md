# KavachX — Executive Summary

**Audit Date:** 2026-12-22  
**Repository Commit:** `7c358d2` (`Add .gitignore and update project files`)  
**Working Tree Status:** `M backend/package-lock.json` (from setup `npm install`), `?? ML/venv/`, `?? Universal_Project_Audit_and_Innovation_Prompt.md`  
**Audit Scope:** Full first-party codebase (`backend/`, `frontend/`, `ML/`, `my.sql`, root docs). Excluded `node_modules/`, `ML/venv/`, `.git/`, `frontend/dist/`.

> **Navigation:** [01 Codebase Audit](./01_CODEBASE_AUDIT.md) • [02 Metrics & Benchmarks](./02_METRICS_AND_BENCHMARKS.md) • [03 Innovation & Research](./03_INNOVATION_AND_RESEARCH.md) • [04 Engineering Roadmap](./04_ENGINEERING_ROADMAP.md) • [05 Resume & Portfolio](./05_RESUME_AND_PORTFOLIO.md)

---

## 1. Project Profile & Current Health

**KavachX** is a multi-tenant cyber-physical security monitoring and threat-response prototype targeting three critical infrastructure sectors: **Healthcare**, **Smart Agriculture**, and **Urban Municipal Systems**. It comprises a React/Vite/Tailwind operator UI (`frontend/`), a Node.js/Express resilience gateway (`backend/`) backed by PostgreSQL (Supabase) and Redis, and a Python/Flask ML inference service (`ML/`) serving a `MultiOutputClassifier(LGBMClassifier)` bundle.

| Dimension | Current State | Summary |
| :--- | :--- | :--- |
| **Security Posture** | **Critical Risk** | Self-assigned `ADMIN` role on registration, hardcoded `'supersecret'` JWT fallback, unauthenticated `/api/events/ingest`, unused `roleMiddleware`, and wide-open `USING (true)` RLS policies in `my.sql`. |
| **ML Pipeline Integrity** | **Degraded / Misaligned** | 11 of 25 model features (`44%`) silently default to `0` at inference; `Normal` traffic can be scored `"Medium"` severity; `app.py` calls `.predict()` + `.predict_proba()` (double inference) and emits a `UserWarning` per request. |
| **Reliability & Concurrency** | **Prototype-Grade** | Synchronous ingestion blocks on DB + 3 Redis calls + 8s ML timeout + email; `setTimeout` auto-resolution is lost on restart; `response.service.js` writes `security:blocked_ips` to Redis but nothing enforces it. |
| **Frontend & UX** | **Functional UI, Rough Edges** | Working dashboard, Recharts, PDF export, and SSE log stream, but `Alerts.jsx` polls `SELECT * FROM alerts` every 2s, `AstraXfront.jsx` leaks SSE/intervals, and `VerifyOTP → ResetPassword` handoff is broken. |
| **Testing & Operations** | **Minimal** | Zero automated unit, integration, or E2E tests; no CI/CD; ML runs on Flask dev server; `npm audit` reports 13 backend and 23 frontend dependency vulnerabilities. |

---

## 2. Verified Strengths (Preserve These)

1. **Clean 3-Tier Separation:** Express gateway (`backend/src/`), React operator hub (`frontend/src/`), and Python ML service (`ML/`) are cleanly decoupled over HTTP/JSON.
2. **Parameterized SQL Queries:** All active backend controllers and services use `pg` `Pool` parameterized queries (`$1, $2, ...`), avoiding SQL injection in Express endpoints.
3. **HTTP-Only Cookie Auth:** JWTs are stored in `httpOnly` cookies (`backend/src/controllers/auth.controller.js:107-112`), preventing `localStorage` token theft via XSS.
4. **Domain-Oriented Operator UX:** Sector-scoped views, live SSE log streaming (`AstraXfront.jsx`), alert grouping (`Alerts.jsx`), and PDF dossier export (`Dashboard.jsx`) form a compelling product foundation.

---

## 3. Top 5 Urgent Risks

1. **C-01 (Critical): Privilege Escalation on Registration** — `POST /api/auth/register` accepts `role` directly from `req.body` (`backend/src/controllers/auth.controller.js:8`), allowing any external user to register as `ADMIN`.
2. **C-02 (Critical): Hardcoded JWT Secret Fallback** — `auth.middleware.js:11` and `auth.controller.js:103` fall back to `'supersecret'` if `JWT_SECRET` is unset, enabling arbitrary JWT forgery.
3. **H-01 (High): 44% Missing ML Features at Inference** — `BUNDLE["feature_cols"]` expects 25 features, but `ML/core/processor.py` + 36-feature payloads only supply 14 of them; 11 features silently default to `0` (`ML/app.py:55`), while simulator scripts in `backend/scripts/` send legacy keys that `eventProcessor.service.js` never reads.
4. **H-02 (High): Unauthenticated Ingestion & Unenforced IP Blocking** — `POST /api/events/ingest` is completely open (`api_keys` table is never checked), `metadata.ip` can spoof `remoteIp`, and `security:blocked_ips` in Redis is never enforced by any middleware.
5. **H-03 (High): Cross-Sector IDOR & Unused `roleMiddleware`** — `GET /api/alerts/:id`, `PATCH /api/alerts/:id/resolve`, `POST /api/responses/*`, and `POST /api/dashboard/send-dossier` lack role and `SECTOR_OWNER` isolation checks; `my.sql` RLS policies are all `USING (true)`.

---

## 4. Measured Baselines (Local Verification)

- **ML Model Cold Load (`ML/model/cybersecurity_model.pkl`):** `4.2793 s` (with 4 `InconsistentVersionWarning`s: trained on `scikit-learn 1.8.0`, running on `1.10.0`).
- **ML Direct Pipeline (500 iters, 50 warmup):** p50 `9.773 ms`, p95 `21.9 ms`, p99 `35.688 ms`, throughput `85.75 req/s`.
- **ML Flask `test_client` `/predict` (200 iters, 20 warmup):** p50 `19.537 ms`, p95 `36.705 ms`, p99 `58.935 ms`, throughput `52.1 req/s`.
- **Frontend Production Build (`vite build`):** `10.54 s`, 2,576 modules, main JS chunk `1,376.32 kB` (`392.58 kB` gzipped).
- **Dependency Vulnerabilities (`npm audit`):** Backend `13` (1 critical, 8 high, 4 moderate); Frontend `23` (2 critical, 11 high, 9 moderate, 1 low).
- **Backend DB / Redis / E2E HTTP Latency:** **NOT MEASURED** (no live PostgreSQL/Supabase or Redis instance configured).

---

## 5. Top Opportunities & Recommended Next Actions

1. **Most Urgent Fix (Phase 0):** Lock down registration roles, remove `'supersecret'` JWT fallback, enforce `roleMiddleware` + sector scoping + `api_keys` validation, and fix the `VerifyOTP → ResetPassword` broken handoff.
2. **Biggest Measurable Improvement:** Align the 25-feature ML schema + `processor.py` + `eventProcessor.service.js`, eliminate double inference (`.predict()` + `.predict_proba()`) and per-request `UserWarning`s, and move to Gunicorn/Waitress or ONNX Runtime + Redis Streams async ingestion.
3. **Strongest Advanced Feature:** Stateful per-IP/per-sector Redis Lua sliding-window correlation with staged `Flag → Throttle → Block` enforcement (actually enforcing `security:blocked_ips`) and persistent job queues (BullMQ/Redis) replacing volatile `setTimeout`.
4. **Best Research Experiment:** **Split Conformal Prediction + SHAP Attribution over LightGBM/ONNX** evaluated on **CICIoT2023 / TON_IoT / Edge-IIoTset** to guarantee bounded false-positive/coverage rates on unseen cyber-physical attacks and eliminate ad-hoc `fp_prob` heuristics.
5. **Single Next Task to Approve:** Execute **Phase 0** security & ML schema alignment fixes with an automated integration test suite before adding any new features.
