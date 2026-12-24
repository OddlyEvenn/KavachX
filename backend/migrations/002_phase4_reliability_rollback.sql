-- Rollback: 002_phase4_reliability_rollback.sql
BEGIN;

DROP INDEX IF EXISTS idx_alerts_created_at_id;
DROP INDEX IF EXISTS idx_scheduled_jobs_due;
DROP TABLE IF EXISTS scheduled_jobs;
DROP INDEX IF EXISTS idx_outbox_pending;
DROP TABLE IF EXISTS outbox_events;
ALTER TABLE events DROP COLUMN IF EXISTS idempotency_key;

COMMIT;
