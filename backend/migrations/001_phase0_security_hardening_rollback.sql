-- Rollback: 001_phase0_security_hardening_rollback.sql
-- Purpose: Reverts Phase 00 schema additions/indexes/RLS changes.
-- Note: Hashed API keys cannot be un-hashed; rotate keys after rollback if needed.

BEGIN;

DROP INDEX IF EXISTS idx_api_keys_hash_active;
DROP INDEX IF EXISTS idx_otp_email_purpose_expires;
DROP INDEX IF EXISTS idx_alerts_status_sector_created_at;
DROP INDEX IF EXISTS idx_events_sector_created_at;

ALTER TABLE settings_security DISABLE ROW LEVEL SECURITY;
ALTER TABLE settings_notifications DISABLE ROW LEVEL SECURITY;
ALTER TABLE api_keys DISABLE ROW LEVEL SECURITY;
ALTER TABLE sectors DISABLE ROW LEVEL SECURITY;

ALTER TABLE api_keys
    DROP COLUMN IF EXISTS sector,
    DROP COLUMN IF EXISTS key_prefix,
    DROP COLUMN IF EXISTS key_hash;

ALTER TABLE otp_verifications
    DROP COLUMN IF EXISTS attempts;

COMMIT;
