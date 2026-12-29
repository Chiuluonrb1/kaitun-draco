-- PostgreSQL baseline schema. Apply only after reviewing for the target deployment.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE admins (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner','super_admin','security_admin','viewer')),
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE devices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('android','ios')),
    app_version TEXT,
    credential_digest TEXT UNIQUE,
    enrolled_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE enrollment_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_digest TEXT NOT NULL UNIQUE,
    created_by UUID NOT NULL REFERENCES admins(id),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_admin_id UUID REFERENCES admins(id),
    device_id UUID REFERENCES devices(id),
    event_type TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success','denied','failure')),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_created_at_idx ON audit_events(created_at DESC);
CREATE INDEX audit_events_device_id_idx ON audit_events(device_id, created_at DESC);

CREATE TABLE scan_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id UUID NOT NULL REFERENCES devices(id),
    scan_type TEXT NOT NULL CHECK (scan_type IN ('quick','deep')),
    engine_version TEXT NOT NULL,
    definition_version TEXT NOT NULL,
    summary JSONB NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX scan_results_device_completed_idx ON scan_results(device_id, completed_at DESC);

CREATE TABLE screen_consents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id UUID NOT NULL REFERENCES devices(id),
    platform_session_ref TEXT NOT NULL,
    consented_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ NOT NULL,
    UNIQUE(device_id, platform_session_ref)
);

CREATE TABLE screen_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id UUID NOT NULL REFERENCES devices(id),
    admin_id UUID NOT NULL REFERENCES admins(id),
    consent_id UUID NOT NULL REFERENCES screen_consents(id),
    state TEXT NOT NULL CHECK (state IN ('requested','active','ended','revoked','expired')),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at)
);
CREATE INDEX screen_sessions_device_created_idx ON screen_sessions(device_id, created_at DESC);

-- Store no screenshots or video segments in these tables. Stream media must remain
-- end-to-end encrypted and be delivered only during a currently valid OS consent.
