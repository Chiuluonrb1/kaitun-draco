-- PostgreSQL baseline schema. Apply after reviewing target deployment settings.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE admins (
    id BIGSERIAL PRIMARY KEY,
    email VARCHAR(320) NOT NULL UNIQUE,
    password_hash VARCHAR(512) NOT NULL,
    role VARCHAR(32) NOT NULL CHECK (role IN ('owner','super_admin','security_admin','viewer')),
    mfa_secret VARCHAR(512),
    mfa_pending_secret VARCHAR(512),
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE admin_sessions (
    id BIGSERIAL PRIMARY KEY,
    jti VARCHAR(128) NOT NULL UNIQUE,
    admin_id BIGINT NOT NULL REFERENCES admins(id),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX admin_sessions_admin_id_idx ON admin_sessions(admin_id);

CREATE TABLE login_attempts (
    email VARCHAR(320) PRIMARY KEY,
    failed_count INTEGER NOT NULL DEFAULT 0,
    window_started_at TIMESTAMPTZ NOT NULL,
    locked_until TIMESTAMPTZ
);

CREATE TABLE devices (
    id VARCHAR(36) PRIMARY KEY,
    display_name VARCHAR(120) NOT NULL,
    platform VARCHAR(16) NOT NULL CHECK (platform IN ('android','ios')),
    app_version VARCHAR(40),
    credential_digest CHAR(64) NOT NULL UNIQUE,
    created_by_admin_id BIGINT NOT NULL REFERENCES admins(id),
    enrolled_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);

CREATE TABLE enrollment_tokens (
    id VARCHAR(36) PRIMARY KEY,
    token_digest CHAR(64) NOT NULL UNIQUE,
    created_by_admin_id BIGINT NOT NULL REFERENCES admins(id),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_events (
    id BIGSERIAL PRIMARY KEY,
    actor_admin_id BIGINT REFERENCES admins(id),
    device_id VARCHAR(36) REFERENCES devices(id),
    event_type TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success','denied','failure')),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_created_at_idx ON audit_events(created_at DESC);
CREATE INDEX audit_events_device_id_idx ON audit_events(device_id, created_at DESC);

CREATE TABLE scan_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id VARCHAR(36) NOT NULL REFERENCES devices(id),
    scan_type TEXT NOT NULL CHECK (scan_type IN ('quick','deep')),
    engine_version TEXT NOT NULL,
    definition_version TEXT NOT NULL,
    summary JSONB NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX scan_results_device_completed_idx ON scan_results(device_id, completed_at DESC);


CREATE TABLE firewall_rules (
    id VARCHAR(36) PRIMARY KEY,
    domain VARCHAR(253) NOT NULL UNIQUE,
    category VARCHAR(24) NOT NULL CHECK (category IN ('malware','phishing','tracking','manual')),
    note VARCHAR(240) NOT NULL DEFAULT '',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT NOT NULL REFERENCES admins(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX firewall_rules_enabled_domain_idx ON firewall_rules(enabled, domain);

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
    admin_id BIGINT NOT NULL REFERENCES admins(id),
    consent_id UUID NOT NULL REFERENCES screen_consents(id),
    state TEXT NOT NULL CHECK (state IN ('requested','active','ended','revoked','expired')),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at)
);
CREATE INDEX screen_sessions_device_created_idx ON screen_sessions(device_id, created_at DESC);


CREATE TABLE screen_tickets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES screen_sessions(id),
    audience VARCHAR(16) NOT NULL CHECK (audience IN ('device','viewer')),
    admin_id BIGINT REFERENCES admins(id),
    device_id VARCHAR(36) REFERENCES devices(id),
    token_digest CHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX screen_tickets_session_id_idx ON screen_tickets(session_id);

-- Stream media is not stored in these tables. WebSocket signaling tickets are
-- single-use and short-lived. Media must remain end-to-end encrypted and be
-- available only while a current OS-level consent remains valid.
