# ADR-005: Phase 04 Redis Streams Async Ingestion, Lua Correlation & Keyset Pagination

- **Status:** Accepted
- **Date:** 2026-12-24
- **Phase:** Phase 04 — Scalable Ingestion and Reliability

## Context
Synchronous `POST /api/events/ingest` blocked on Postgres + 3 Redis calls + 8s ML timeout + Brevo email against a `max: 5` PG pool. Additionally, `alert.service.js` used volatile `setTimeout` timers, `executeBulkResponse` had an N+1 RMW race, `GET /api/alerts` ran unbounded `SELECT *`, and `Dashboard.jsx` displayed `Math.random()` telemetry.

## Decisions
1. **Redis Streams + Consumer Worker (`ingestionQueue.service.js`, `ingestionWorker.js`):** When `ASYNC_INGEST=true`, `/api/events/ingest` enforces `Idempotency-Key` deduplication and `MAX_STREAM_BACKLOG` (`503` backpressure), enqueues to `stream:events` (`202 Accepted`), and ACKs only after DB commit (moving poison messages to `stream:events:dlq` after 3 deliveries).
2. **Atomic Redis Lua Sliding Window (`redisWindow.js`):** Single-roundtrip `EVAL` scoped per `(sector, ip)` with `ZCARD` and bounded `EXPIRE`.
3. **Shadow Blocklist Middleware (`blocklist.middleware.js`):** Checks `security:blocked_ips` in shadow mode by default (`BLOCKLIST_ENFORCE=false`).
4. **Durable Jobs, Outbox & Keyset Pagination (`002_phase4_reliability.sql`):** Replaced `setTimeout` with `scheduled_jobs` (LOW-severity operational archival only), added `outbox_events`, converted `GET /api/alerts` to keyset cursor pagination, converted `executeBulkResponse` to a single atomic `UPDATE ... WHERE id = ANY(...)`, and removed `Math.random()` from `Dashboard.jsx`.
