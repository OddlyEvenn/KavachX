# ADR-001: Phase 00 Security Hardening & ML Contract Enforcement

- **Status:** Accepted
- **Date:** 2026-12-22
- **Phase:** Phase 00 — Critical Security and Correctness

## Context
The initial audit revealed critical security and correctness gaps:
1. Public registration accepted `role` from `req.body` (`ADMIN` self-assignment) and JWT verification fell back to `'supersecret'`.
2. `/api/events/ingest` was unauthenticated, `api_keys` were stored in plaintext and never checked, and `metadata.ip` could overwrite the peer IP.
3. `SECTOR_OWNER` isolation was missing on alert detail/resolve, response execution, dossier dispatch, and dashboard sector health.
4. `ML/app.py` silently zero-filled 11 missing features (`44%` of `feature_cols`), ran `.predict()` + `.predict_proba()` twice, scored `Normal` traffic as `Medium`, and `eventProcessor.service.js` created threat alerts for `Normal` traffic and `ML_UNAVAILABLE` states.

## Decisions
1. **Fail-Fast Secret Validation & Least-Privilege Auth:** `backend/src/config/security.js` enforces `JWT_SECRET.length >= 32` at startup. Public registration is strictly locked to `ANALYST` (`403` on privileged role attempts). `authMiddleware` checks `is_active` and `is_verified` in PostgreSQL on every request.
2. **Hashed Scoped API Keys + Peer IP Separation:** Sensor ingestion requires `X-API-Key` matched via SHA-256 (`api_keys.key_hash`) with optional sector binding. `events.controller.js` separates `reported_ip` from `peer_ip` (`req.ip`).
3. **Custom-Header CSRF + HTML Escaping:** Cookie-authenticated state-changing requests require `X-Requested-With: XMLHttpRequest` (sent by `axiosInstance.js`). All HTML email templates escape dynamic fields.
4. **Honest ML Contract (No Silent Zero-Fill):** `ML/app.py` rejects missing required `feature_cols` with HTTP `422` and non-finite/invalid inputs with HTTP `400`, verifies `cybersecurity_model.pkl` SHA-256 before `joblib.load()`, uses a single `predict_proba` pass with `DataFrame` feature names, and returns `risk_score: 0.0` / `severity_score: "None"` for `Normal` traffic. `mlClient.js` and `eventProcessor.service.js` treat `422`/`503` as explicit degraded state (`severity: null`) without creating fake threat alerts.

## Consequences
- Legacy 36-feature payloads that omit 11 of the 25 trained model features now receive `422` from `/predict` and `ML_DEGRADED_SCHEMA` on the backend until Phase 01/02 retrains on official datasets with an aligned schema.
- Existing plaintext rows in `api_keys` must be migrated via `backend/migrations/001_phase0_security_hardening.sql` (or rotated).
