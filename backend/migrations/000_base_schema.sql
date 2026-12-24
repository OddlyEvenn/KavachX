-- Base schema for KavachX PostgreSQL / NeonDB
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'ANALYST',
    name TEXT NOT NULL,
    sector TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS otp_verifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL,
    otp_code TEXT NOT NULL,
    purpose TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sector TEXT NOT NULL,
    device_id TEXT,
    type TEXT,
    severity TEXT NOT NULL DEFAULT 'LOW',
    event_type TEXT,
    metadata JSONB DEFAULT '{}'::jsonb,
    idempotency_key TEXT UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS type TEXT,
    ADD COLUMN IF NOT EXISTS severity TEXT NOT NULL DEFAULT 'LOW';

CREATE TABLE IF NOT EXISTS alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sector TEXT NOT NULL,
    type TEXT NOT NULL,
    severity TEXT NOT NULL,
    score DOUBLE PRECISION DEFAULT 0,
    explanation TEXT,
    metadata JSONB DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    resolution_type TEXT,
    resolved_at TIMESTAMP WITH TIME ZONE,
    resolution_notes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    label TEXT,
    key_value TEXT,
    key_hash TEXT UNIQUE,
    key_prefix TEXT,
    sector TEXT CHECK (sector IN ('HEALTHCARE', 'AGRICULTURE', 'URBAN')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sectors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT UNIQUE NOT NULL,
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    owner_id UUID REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS settings_security (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    low_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.3,
    medium_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.6,
    high_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.85,
    auto_response BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS settings_notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    admin_email TEXT,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS responses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id UUID REFERENCES alerts(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    target TEXT,
    status TEXT NOT NULL DEFAULT 'EXECUTED',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

INSERT INTO sectors (name, is_enabled)
VALUES ('HEALTHCARE', TRUE), ('AGRICULTURE', TRUE), ('URBAN', TRUE)
ON CONFLICT (name) DO NOTHING;

INSERT INTO settings_security (low_threshold, medium_threshold, high_threshold, auto_response)
SELECT 0.3, 0.6, 0.85, FALSE
WHERE NOT EXISTS (SELECT 1 FROM settings_security);

INSERT INTO settings_notifications (email_enabled, admin_email)
SELECT FALSE, 'pateleven8@gmail.com'
WHERE NOT EXISTS (SELECT 1 FROM settings_notifications);
