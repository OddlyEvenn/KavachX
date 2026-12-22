-- Migration: 001_phase0_security_hardening.sql
-- Purpose: Harden RLS, revoke public/anon grants, add hashed API key columns, OTP attempt tracking, and core indexes.
-- Note: Take a pg_dump snapshot before applying in staging/production.

BEGIN;

-- 1. OTP attempt tracking
ALTER TABLE otp_verifications
    ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0;

-- 2. Scoped & hashed API keys
ALTER TABLE api_keys
    ADD COLUMN IF NOT EXISTS key_hash TEXT UNIQUE,
    ADD COLUMN IF NOT EXISTS key_prefix TEXT,
    ADD COLUMN IF NOT EXISTS sector TEXT CHECK (sector IN ('HEALTHCARE', 'AGRICULTURE', 'URBAN'));

-- Backfill SHA-256 hashes for any legacy plaintext keys (requires pgcrypto)
CREATE EXTENSION IF NOT EXISTS pgcrypto;
UPDATE api_keys
SET
    key_hash = encode(digest(key_value, 'sha256'), 'hex'),
    key_prefix = left(key_value, 11),
    key_value = '***MIGRATED***'
WHERE key_hash IS NULL AND key_value IS NOT NULL AND key_value <> '***REDACTED***';

-- 3. Performance indexes
CREATE INDEX IF NOT EXISTS idx_events_sector_created_at ON events (sector, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status_sector_created_at ON alerts (status, sector, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_otp_email_purpose_expires ON otp_verifications (email, purpose, expires_at DESC);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash_active ON api_keys (key_hash) WHERE is_active = TRUE;

-- 4. Enable RLS on all tables and drop permissive USING (true) policies
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE otp_verifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
ALTER TABLE alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_security ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE sectors ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Allow public insert" ON users;
DROP POLICY IF EXISTS "Allow public select" ON users;
DROP POLICY IF EXISTS "Allow public update" ON users;
DROP POLICY IF EXISTS "Allow public OTP" ON otp_verifications;
DROP POLICY IF EXISTS "Allow public events" ON events;
DROP POLICY IF EXISTS "Allow public alerts" ON alerts;

-- Deny direct PostgREST access for anon and authenticated roles when Supabase roles exist
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM authenticated;
    END IF;
END $$;

COMMIT;
