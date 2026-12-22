# KavachX — Codebase Audit

**Audit Date:** 2026-12-22 | **Commit:** `7c358d2` | **Working Tree:** `M backend/package-lock.json`, `?? ML/venv/`, `?? Universal_Project_Audit_and_Innovation_Prompt.md`  
**Back to:** [00 Executive Summary](./00_EXECUTIVE_SUMMARY.md)

---

## 1. Coverage Ledger

| Module / Directory | Inspection Depth | Status | Notes |
| :--- | :--- | :--- | :--- |
| `my.sql` | Full (`1-116`) | Audited | Schema + RLS policies inspected |
| `backend/src/index.js`, `config/` | Full | Audited | Express app, middleware, CORS |
| `backend/src/middleware/*` | Full | Audited | `auth`, `role`, `error` |
| `backend/src/routes/*` | Full | Audited | All 8 route files |
| `backend/src/controllers/*` | Full | Audited | All 7 controllers |
| `backend/src/services/*` | Full | Audited | `eventProcessor`, `alert`, `response` |
| `backend/src/utils/*` | Full | Audited | `db`, `redisClient`, `mlClient`, `mailer`, `logBroadcaster`, `init-db`, `verify-schema`, `supabaseClient`, `constants` |
| `backend/scripts/*` | Full (9 scripts) | Audited | Simulator scripts compared |
| `ML/app.py`, `ML/core/*`, `ML/requirements.txt` | Full | Audited | Model bundle `.pkl` also inspected via Python |
| `frontend/src/*`, `vercel.json` | Full | Audited | Pages, components, context, API client |
| Root & `ML/` Markdown Docs | Full | Audited | Cross-checked against implementation |
| `node_modules/`, `ML/venv/`, `.git/`, `frontend/dist/` | Excluded | Inventory only | Audited via `npm audit` and `pip` install |

---

## 2. Current Architecture & Execution Flow

```mermaid
flowchart LR
    Sim["AstraXfront / Scripts"] -->|"POST /api/events/ingest (No Auth)"| GW["Express Gateway (backend/src)"]
    GW -->|"INSERT events (severity='LOW')"| PG[("PostgreSQL / Supabase")]
    GW -->|"3x Redis calls (ZSET window)"| RD[("Redis")]
    GW -->|"POST /predict (8s timeout, 36 raw keys)"| ML["Flask ML API (ML/app.py)"]
    ML -->|"engineer_features_row (7/25) + LGBM x2"| ML
    ML -->|"attack_type, risk_score, severity"| GW
    GW -->|"INSERT alerts (all events incl. Normal)"| PG
    GW -->|"setTimeout 5s/10s autoResolve"| GW
    GW -->|"HIGH: Brevo email"| Mail["Brevo SMTP/API"]
    UI["React Dashboard / Alerts (2s-30s poll)"] <-->|"HTTP-Only JWT Cookie"| GW
    UI <-->|"SSE /api/simulator/logs (No Auth)"| GW
```

---

## 3. Security Findings

### Critical

- **[SEC-01] Privilege Escalation via Self-Assigned Role on Registration**
  - **Confidence:** High | **Verification:** Verified in code
  - **Evidence:** `backend/src/controllers/auth.controller.js:7-34`, `my.sql:6`
  - **Trigger:** `POST /api/auth/register` with `{"role": "ADMIN", ...}` followed by OTP verification.
  - **Root Cause:** `register` destructures `role` directly from `req.body` (`line 8`) and inserts it into `users` (`lines 21-31`) without restricting privileged roles.
  - **Impact:** Any unauthenticated attacker can create an `ADMIN` account.
  - **Fix:** Force `role = 'ANALYST'` (or lowest-privilege default) on public registration; require admin-authenticated provisioning for `ADMIN` / `SECTOR_OWNER`.
  - **Regression Test:** `POST /api/auth/register` with `role: 'ADMIN'` must either reject (`403`/`400`) or ignore and assign default role.
  - **Effort:** S | **Dependencies:** None.

- **[SEC-02] Hardcoded Fallback JWT Secret (`'supersecret'`)**
  - **Confidence:** High | **Verification:** Verified in code
  - **Evidence:** `backend/src/middleware/auth.middleware.js:11`, `backend/src/controllers/auth.controller.js:103`
  - **Trigger:** `process.env.JWT_SECRET` is unset or empty.
  - **Root Cause:** Both `jwt.verify` and `jwt.sign` use `process.env.JWT_SECRET || 'supersecret'`.
  - **Impact:** Complete authentication bypass via forged HS256 JWTs with arbitrary `id`, `role`, and `sector`.
  - **Fix:** Remove `'supersecret'` fallback; fail fast on startup if `JWT_SECRET` is missing or `< 32` chars.
  - **Regression Test:** Startup test asserts process exits non-zero when `JWT_SECRET` is unset.
  - **Effort:** S | **Dependencies:** None.

### High

- **[SEC-03] Unauthenticated Event Ingestion & Unused `api_keys` Enforcement**
  - **Confidence:** High | **Verification:** Verified in code
  - **Evidence:** `backend/src/routes/events.routes.js:7-8`, `backend/src/controllers/events.controller.js:4-37`, `my.sql:63-69`, `backend/src/controllers/settings.controller.js:58-82`
  - **Trigger:** Any unauthenticated client `POST`s to `/api/events/ingest`.
  - **Root Cause:** No API key middleware validates `X-API-Key` against `api_keys`; `metadata.ip` also overwrites `remoteIp` at `events.controller.js:18` (`{ ip: remoteIp, ...metadata }`).
  - **Impact:** Unauthenticated event flooding, alert spoofing, DB/Redis exhaustion, and IP spoofing.
  - **Fix:** Add API key verification middleware (comparing SHA-256 hash against `api_keys`), rate limiting, and keep `ip: remoteIp` last so `metadata.ip` cannot overwrite it.
  - **Effort:** M | **Dependencies:** [SEC-09].

- **[SEC-04] Missing Authorization & Cross-Sector IDOR**
  - **Confidence:** High | **Verification:** Verified in code
  - **Evidence:** `backend/src/controllers/alerts.controller.js:42-67` (`getAlertById`, `resolveAlert`), `backend/src/routes/responses.routes.js:7-8`, `backend/src/controllers/responses.controller.js:3-39`, `backend/src/controllers/dashboard.controller.js:217-245`, `backend/src/middleware/role.middleware.js:1-13` (unused)
  - **Trigger:** A `SECTOR_OWNER` (or any authenticated user) calls `GET /api/alerts/:id`, `PATCH /api/alerts/:id/resolve`, `POST /api/responses/execute(-bulk)`, or `POST /api/dashboard/send-dossier` for another sector.
  - **Root Cause:** `role.middleware.js` is never imported; `getAlertById` and `resolveAlert` omit the `SECTOR_OWNER` filter used in `getAlerts` (`alerts.controller.js:12-16`); `emailDossier` trusts caller-supplied `health`, `risk`, `incidents`.
  - **Impact:** Cross-sector data disclosure, unauthorized mitigation execution (`BLOCK_IP`, `DISABLE_USER`), and spoofed dossier emails.
  - **Fix:** Enforce `roleMiddleware` and `req.user.sector` scoping on all alert, response, and dossier routes; compute dossier metrics server-side.
  - **Effort:** M | **Dependencies:** [SEC-01].

- **[SEC-05] Disabled Users (`is_active = false`) Retain Access**
  - **Confidence:** High | **Verification:** Verified in code
  - **Evidence:** `backend/src/controllers/auth.controller.js:89-117`, `backend/src/middleware/auth.middleware.js:3-17`, `my.sql:10`
  - **Trigger:** Deactivated user logs in or uses an existing 24h JWT cookie.
  - **Root Cause:** `login` checks `is_verified` (`line 97`) but never checks `is_active`; `authMiddleware` does not check revocation/active status.
  - **Impact:** `DISABLE_USER` response action does not actually block user access.
  - **Fix:** Reject `!user.is_active` in `login` and cache revoked/disabled user IDs in Redis checked by `authMiddleware`.
  - **Effort:** S | **Dependencies:** None.

- **[SEC-06] Wide-Open Supabase RLS Policies & Unprotected Governance Tables**
  - **Confidence:** High | **Verification:** Verified in `my.sql:87-113`
  - **Trigger:** Direct PostgREST query using `SUPABASE_ANON_KEY`.
  - **Root Cause:** `users`, `otp_verifications`, `events`, and `alerts` have `USING (true)` / `WITH CHECK (true)` policies; `settings_security`, `settings_notifications`, `api_keys`, and `sectors` lack `ENABLE ROW LEVEL SECURITY`. Contradicts `README.md` claim of *"Strict Row-Level Security"*.
  - **Impact:** Anyone with the anon key can read `users` (password hashes), OTPs, and `api_keys`.
  - **Fix:** Enable RLS on all tables and deny `anon` access (since backend uses `pg` Pool directly).
  - **Effort:** S | **Dependencies:** None.

- **[SEC-07] Weak OTP RNG (`Math.random()`) & Missing Auth Rate Limiting**
  - **Confidence:** High | **Verification:** Verified in `backend/src/controllers/auth.controller.js:12, 57-167`
  - **Root Cause:** 6-digit OTPs generated with `Math.random()`; zero rate limiting or lockout on `/login`, `/verify-otp`, `/register`, `/forgot-password`.
  - **Fix:** Use `crypto.randomInt(100000, 1000000)`, max 5 OTP attempts, and Redis-backed rate limiting.
  - **Effort:** S | **Dependencies:** None.

### Medium & Low Security Findings

- **[SEC-08] (Medium) Unauthenticated SSE Log Stream (`GET /api/simulator/logs`)**: `backend/src/routes/simulator.routes.js:6-47` sets `Access-Control-Allow-Origin: *` and streams all backend `console.*` output publicly. Fix: gate with `protect` + `isAdmin`.
- **[SEC-09] (Medium) Weak Plaintext API Keys**: `backend/src/controllers/settings.controller.js:73` uses `Math.random().toString(36)` and stores/returns plaintext keys. Fix: `crypto.randomBytes(32).toString('hex')` + SHA-256 hash in DB.
- **[SEC-10] (Medium) HTML Injection in Dossier Email**: `backend/src/utils/mailer.js:90-156` interpolates unescaped `req.body` strings into `htmlContent`. Fix: compute server-side + HTML-escape.
- **[SEC-11] (Medium) Missing Schema Validation & Silent Mailer Failures**: `resetPassword` (`auth.controller.js:149`) crashes if `token` is missing; `register` returns `201` even when `sendOTPEmail` returns `{ success: false }`.
- **[SEC-12] (Medium) CSRF Risk on Cookie Auth**: `sameSite: 'none'` in production (`auth.controller.js:110`) without CSRF token on state-changing routes.
- **[SEC-13] (Medium) Unsafe Pickle Deserialization**: `ML/core/loader.py:10` calls `joblib.load()` with no hash/signature check.
- **[SEC-14] (Low) Minor Findings**: Account enumeration (`auth.controller.js:96-100, 123-125`), `ssl: { rejectUnauthorized: false }` (`db.js:10`), `SECTOR_OWNER` leak in `dashboard.controller.js:52-58` (`sectorHealthQuery`), and `npm audit` vulnerabilities (13 backend, 23 frontend).

---

## 4. ML Engine & Pipeline Correctness Findings

- **[ML-01] (High) 44% Missing Model Features at Inference (Schema Drift)**
  - **Evidence:** `ML/app.py:39, 55`, `ML/core/processor.py:7-59`, `ML/model/cybersecurity_model.pkl` (`BUNDLE["feature_cols"]`).
  - **Root Cause:** `BUNDLE["feature_cols"]` expects **25** features, but `processor.py` computes only **7** composite features from 20 raw keys, and the 36-feature payload only provides **7** matching raw keys. **11 required features** (`source_port`, `destination_port`, `protocol_type`, `flow_duration`, `bytes_per_second`, `connection_count_from_ip`, `request_rate`, `login_attempt_rate`, `response_code_distribution`, `packet_delay_variation`, `suspicious_process_count`) silently default to `0` (`app.py:55`). Meanwhile `backend/scripts/*.js` send legacy metadata (`packet_size`, `cpu_usage_percent`, etc.) ignored by `eventProcessor.service.js:60-114`.
  - **Fix:** Align feature extractor, training pipeline, `eventProcessor.service.js`, and simulator payloads to a single versioned JSON schema (e.g., Pydantic + Zod).

- **[ML-02] (High) `Normal` Traffic Can Be Scored `"Medium"` Severity & Auto-Resolved as Threat**
  - **Evidence:** `ML/core/engine.py:24-34`, `ML/app.py:63-70`, `backend/src/services/eventProcessor.service.js:126-141`, `backend/src/services/alert.service.js:34, 57-65`
  - **Root Cause:** `calculate_risk_score` adds `confidence * 0.35` even when `attack_type == "Normal"`. On the backend, `eventProcessor` passes `severity: null` for `Normal`, `alert.service.js:34` converts `null` to `'LOW'`, inserts an alert row, and schedules a 5s `setTimeout` auto-resolve.
  - **Fix:** Return `risk_score = 0.0` / `severity = "None"` when `attack_type == "Normal"` and `attack_detected == False`; skip `alerts` insertion for `Normal` events.

- **[ML-03] (High) Double Inference & Per-Request `UserWarning` Overhead**
  - **Evidence:** `ML/app.py:54-60`, `ML/model/cybersecurity_model.pkl` (`StandardScaler` fitted with feature names on `sklearn 1.8.0`, running on `1.10.0`).
  - **Root Cause:** `app.py` calls both `model.predict(X_sc)` and `model.predict_proba(X_sc)` (running both LightGBM estimators twice) and passes a raw `np.ndarray` to `StandardScaler`, triggering a `UserWarning` on every request.
  - **Fix:** Derive `preds` from `np.argmax(probas, axis=...)` in a single `predict_proba` pass, pass a DataFrame or strip `feature_names_in_`, and pin `scikit-learn` or export to ONNX.

- **[ML-04] (Medium) Division-by-Zero & Negative-Input `NaN`/`-inf` in `processor.py`**
  - **Evidence:** `ML/core/processor.py:3-5, 19, 41, 47`
  - **Root Cause:** `phishing_risk_score` divides by `(domain_age + 1)` (`ZeroDivisionError` at `-1`); `np.log1p(x)` produces `-inf`/`NaN` for `x <= -1`; `None` JSON values raise `TypeError` -> HTTP 500 leaking `str(e)` (`ML/app.py:92`).

- **[ML-05] (Medium) `/health` Returns HTTP 200 Even When Model Fails to Load**
  - **Evidence:** `ML/app.py:26-32`, `ML/core/loader.py:13-15`
  - **Fix:** Return HTTP `503` when `BUNDLE is None`.

- **[ML-06] (Medium) Docs vs. Implementation Drift (`ML/README.md`)**
  - `ML/README.md` claims Isolation Forest + XGBoost, FastAPI + `uvicorn`, and `"reason"` explainability; actual code is `MultiOutputClassifier(LGBMClassifier)` + Flask dev server (`app.run()`) with no explainability output; `ML/requirements.txt` contains unused `tensorflow`, `xgboost`, `matplotlib`, `seaborn`, `imbalanced-learn`.

---

## 5. Concurrency, Reliability & Performance Findings

- **[REL-01] (High) Unenforced `security:blocked_ips` & Missing Autonomous Mitigation**
  - **Evidence:** `backend/src/services/response.service.js:13, 78`, `backend/src/services/eventProcessor.service.js:138-157`
  - **Root Cause:** `response.service.js` adds IPs to Redis set `security:blocked_ips`, but no Express middleware checks it; autonomous response is never triggered from `eventProcessor.service.js` (manual HTTP trigger only), despite `README.md` and `settings_security.auto_response`.

- **[REL-02] (High) Non-Atomic Redis Sliding Window & Sector-Only Keying**
  - **Evidence:** `backend/src/services/eventProcessor.service.js:37-54`
  - **Root Cause:** `zAdd`, `zRemRangeByScore`, and `zRange` run as 3 separate commands (race under concurrency), keyed only by `sector` (mixing all IPs), and `zRange` fetches all JSON payloads just to read `.length` instead of `zCount`.

- **[REL-03] (High) Volatile `setTimeout` Auto-Resolve & Metadata Read-Modify-Write Races**
  - **Evidence:** `backend/src/services/alert.service.js:5-29, 57-67, 92-123`, `backend/src/services/response.service.js:41-58, 99-120`
  - **Root Cause:** `setTimeout` timers are lost on server restart; `resolveAlert` and `response.service.js` read-modify-write `alerts.metadata` without `FOR UPDATE` or `WHERE status = 'ACTIVE'`.

- **[REL-04] (High) Synchronous Ingestion + `max: 5` PG Pool Exhaustion**
  - **Evidence:** `backend/src/controllers/events.controller.js:20-24`, `backend/src/utils/db.js:10`, `backend/src/utils/mlClient.js:71`, `backend/src/utils/mailer.js:74-90`
  - **Root Cause:** `ingestEvent` awaits PG insert + 3 Redis calls + 8s ML timeout + alert insert + Brevo email (no timeout) while holding connections against a `max: 5` PG pool. ML outages fail open as `ML_UNAVAILABLE` alerts (`mlClient.js:97-113`).

- **[REL-05] (Medium) Missing Database Indexes**
  - **Evidence:** `my.sql:25-49` — Zero secondary indexes on `events(sector, created_at)`, `alerts(status, sector, created_at)`, or `otp_verifications(email)`.

- **[REL-06] (Medium) Unhandled Redis Startup Rejection & Broken DB Scripts**
  - **Evidence:** `backend/src/utils/redisClient.js:11-14`, `backend/src/utils/init-db.js:17-43`, `backend/src/utils/verify-schema.js:19-34`.

---

## 6. Frontend, UX & Dead Code Findings

- **[FE-01] (High) Broken `VerifyOTP → ResetPassword` Flow**
  - **Evidence:** `frontend/src/pages/VerifyOTP.jsx:29` passes `state: { email, otp }`, while `frontend/src/pages/ResetPassword.jsx:14` reads `searchParams.get('token')`.

- **[FE-02] (Medium) Unbounded 2s Polling & Missing `401` Interceptor**
  - **Evidence:** `frontend/src/pages/Alerts.jsx:28-34` polls `GET /alerts` (`SELECT * FROM alerts`, no `LIMIT`) every `2000ms` without visibility pause or `AbortController`; `frontend/src/api/axiosInstance.js:5-12` has no `401` interceptor and no `VITE_API_URL` fallback (Vercel rewrite returns `index.html`).

- **[FE-03] (Medium) Resource Leaks in `AstraXfront.jsx` & `Landing.jsx`**
  - **Evidence:** `AstraXfront.jsx:121-145, 182-194` (SSE reconnect `setTimeout` and `setInterval` not cleared on unmount); `Landing.jsx:10-69` ($O(N^2)$ 120-particle `requestAnimationFrame` loop without `cancelAnimationFrame`).

- **[FE-04] (Low) Dead Code & Stubbed Telemetry**
  - **Evidence:** Unused `Login.jsx`, `Register.jsx`, `IPPatternBadge.jsx`, `supabaseClient.js`; `Dashboard.jsx:287-288` uses `Math.random()` for Neural Jitter/Latency Offset; `system.controller.js:19, 40-46` returns hardcoded `history` and unincremented `metrics:requests`; `AlertDetails.jsx:13, 34-36` loses cluster context on page refresh.
