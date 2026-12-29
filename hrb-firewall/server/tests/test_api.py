import os
import tempfile
import base64
import hashlib
import hmac
import struct
import time
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import main
from app.auth import get_db
from app.config import settings
from app.database import Admin, AdminSession, Base
from app.security import hash_password, issue_access_token, verify_access_token


def make_client(role="owner", active=True):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine("sqlite:///" + path, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    admin = Admin(email="test@example.com", password_hash=hash_password("A-long-unique-passphrase-42"), role=role, active=active)
    db.add(admin)
    db.commit()
    admin_id = admin.id
    db.close()

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    main.app.dependency_overrides[get_db] = override_db
    old_secret = (settings.jwt_secret, settings.encryption_key)
    settings.jwt_secret = "test-secret-that-is-long-enough-for-hmac-256"
    settings.encryption_key = "test-encryption-secret-that-is-32-bytes-long"
    token = issue_access_token(str(admin_id), role, settings.jwt_secret)
    claims = verify_access_token(token, settings.jwt_secret)
    db = factory()
    db.add(AdminSession(
        jti=claims["jti"],
        admin_id=admin_id,
        expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc),
    ))
    db.commit()
    db.close()
    client = TestClient(main.app)
    return client, token, engine, path, old_secret


def cleanup(engine, path, old_secret):
    main.app.dependency_overrides.clear()
    settings.jwt_secret, settings.encryption_key = old_secret
    engine.dispose()
    os.unlink(path)


def test_login_and_me():
    client, _, engine, path, old = make_client()
    try:
        response = client.post("/v1/auth/login", json={"email": "test@example.com", "password": "A-long-unique-passphrase-42"})
        assert response.status_code == 200
        token = response.json()["access_token"]
        me = client.get("/v1/admin/me", headers={"Authorization": "Bearer " + token})
        assert me.status_code == 200
        assert me.json()["role"] == "owner"
    finally:
        cleanup(engine, path, old)


def test_viewer_cannot_list_admins_or_start_screen_session():
    client, token, engine, path, old = make_client(role="viewer")
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.get("/v1/admins", headers=headers).status_code == 403
        assert client.post("/v1/screen-sessions", headers=headers).status_code == 403
    finally:
        cleanup(engine, path, old)


def test_missing_token_rejected():
    client, _, engine, path, old = make_client()
    try:
        assert client.get("/v1/admin/me").status_code == 401
    finally:
        cleanup(engine, path, old)


def test_logout_revokes_access_token():
    client, token, engine, path, old = make_client()
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.post("/v1/auth/logout", headers=headers).status_code == 200
        assert client.get("/v1/admin/me", headers=headers).status_code == 401
    finally:
        cleanup(engine, path, old)


def test_five_failed_logins_trigger_temporary_lockout():
    client, _, engine, path, old = make_client()
    try:
        payload = {"email": "test@example.com", "password": "not-the-right-password"}
        for _ in range(5):
            assert client.post("/v1/auth/login", json=payload).status_code == 401
        assert client.post("/v1/auth/login", json=payload).status_code == 429
    finally:
        cleanup(engine, path, old)


def test_owner_can_create_non_owner_admin_and_audit_it():
    client, token, engine, path, old = make_client(role="owner")
    try:
        headers = {"Authorization": "Bearer " + token}
        response = client.post("/v1/admins", headers=headers, json={
            "email": "security@example.com",
            "password": "Another-long-passphrase-43",
            "role": "security_admin",
        })
        assert response.status_code == 201
        assert response.json()["role"] == "security_admin"
        audit = client.get("/v1/audit", headers=headers)
        assert audit.status_code == 200
        assert any(item["event_type"] == "admin.created" for item in audit.json())
    finally:
        cleanup(engine, path, old)


def test_owner_cannot_create_another_owner_via_api():
    client, token, engine, path, old = make_client(role="owner")
    try:
        headers = {"Authorization": "Bearer " + token}
        response = client.post("/v1/admins", headers=headers, json={
            "email": "other-owner@example.com",
            "password": "Another-long-passphrase-43",
            "role": "owner",
        })
        assert response.status_code == 422
    finally:
        cleanup(engine, path, old)


def test_viewer_can_read_audit_but_cannot_create_admin():
    client, token, engine, path, old = make_client(role="viewer")
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.get("/v1/audit", headers=headers).status_code == 200
        response = client.post("/v1/admins", headers=headers, json={
            "email": "new@example.com",
            "password": "Another-long-passphrase-43",
            "role": "viewer",
        })
        assert response.status_code == 403
    finally:
        cleanup(engine, path, old)


def test_screen_route_requires_request_payload_and_scan_requires_device_auth():
    client, token, engine, path, old = make_client(role="owner")
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.post("/v1/screen-sessions", headers=headers).status_code == 422
        assert client.post("/v1/scans", headers=headers, json={}).status_code == 401
    finally:
        cleanup(engine, path, old)


def test_device_enrollment_token_is_single_use_and_device_credential_works():
    client, admin_token, engine, path, old = make_client(role="owner")
    try:
        admin_headers = {"Authorization": "Bearer " + admin_token}
        invite_response = client.post("/v1/devices/enrollment-tokens", headers=admin_headers, json={"expires_minutes": 10})
        assert invite_response.status_code == 201
        invite = invite_response.json()["enrollment_token"]
        enroll_response = client.post("/v1/devices/enroll", json={
            "enrollment_token": invite,
            "display_name": "Test Android",
            "platform": "android",
            "app_version": "0.1-test",
        })
        assert enroll_response.status_code == 201
        enrolled = enroll_response.json()
        device_headers = {"Authorization": "Bearer " + enrolled["device_credential"]}
        heartbeat = client.post("/v1/device/heartbeat", headers=device_headers)
        assert heartbeat.status_code == 200
        assert heartbeat.json()["device_id"] == enrolled["device_id"]
        scan_response = client.post("/v1/scans", headers=device_headers, json={
            "scan_type": "deep",
            "engine_version": "android-static-0.1",
            "definition_version": "local-heuristics",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "findings": [{
                "package_name": "com.example.demo",
                "app_label": "Demo",
                "apk_sha256": "a" * 64,
                "signer_sha256": "b" * 64,
                "risk": "medium",
                "reasons": ["Requests a sensitive permission"]
            }]
        })
        assert scan_response.status_code == 201
        scan_rows = client.get("/v1/devices/" + enrolled["device_id"] + "/scans", headers=admin_headers)
        assert scan_rows.status_code == 200
        assert scan_rows.json()[0]["summary"]["medium_risk"] == 1
        replay = client.post("/v1/devices/enroll", json={
            "enrollment_token": invite,
            "display_name": "Second Device",
            "platform": "ios",
        })
        assert replay.status_code == 401
        revoke = client.delete("/v1/devices/" + enrolled["device_id"], headers=admin_headers)
        assert revoke.status_code == 200
        assert client.post("/v1/device/heartbeat", headers=device_headers).status_code == 401
    finally:
        cleanup(engine, path, old)


def test_viewer_cannot_create_device_enrollment_token():
    client, token, engine, path, old = make_client(role="viewer")
    try:
        headers = {"Authorization": "Bearer " + token}
        response = client.post("/v1/devices/enrollment-tokens", headers=headers, json={})
        assert response.status_code == 403
    finally:
        cleanup(engine, path, old)


def make_totp(secret):
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    counter = int(time.time() // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{value:06d}"


def test_mfa_enrollment_encrypts_secret_and_enforces_login():
    client, token, engine, path, old = make_client(role="owner")
    try:
        headers = {"Authorization": "Bearer " + token}
        setup = client.post("/v1/auth/mfa/setup", headers=headers)
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
        with engine.connect() as connection:
            encrypted = connection.execute(text("SELECT mfa_pending_secret FROM admins")).scalar()
        assert encrypted and secret not in encrypted

        code = make_totp(secret)
        assert client.post("/v1/auth/mfa/confirm", headers=headers, json={"code": code}).status_code == 200
        without_code = client.post("/v1/auth/login", json={
            "email": "test@example.com", "password": "A-long-unique-passphrase-42"
        })
        assert without_code.status_code == 401

        code = make_totp(secret)
        login = client.post("/v1/auth/login", json={
            "email": "test@example.com", "password": "A-long-unique-passphrase-42", "totp_code": code
        })
        assert login.status_code == 200

        code = make_totp(secret)
        disabled = client.post("/v1/auth/mfa/disable", headers=headers, json={
            "password": "A-long-unique-passphrase-42", "code": code
        })
        assert disabled.status_code == 200
        assert client.post("/v1/auth/login", json={
            "email": "test@example.com", "password": "A-long-unique-passphrase-42"
        }).status_code == 200
    finally:
        cleanup(engine, path, old)


def test_screen_session_requires_device_consent_and_authorized_admin_viewer_ticket():
    client, owner_token, engine, path, old = make_client(role="owner")
    try:
        owner_headers = {"Authorization": "Bearer " + owner_token}
        invite = client.post("/v1/devices/enrollment-tokens", headers=owner_headers, json={}).json()["enrollment_token"]
        enrolled = client.post("/v1/devices/enroll", json={
            "enrollment_token": invite,
            "display_name": "Screen test phone",
            "platform": "android"
        }).json()
        device_headers = {"Authorization": "Bearer " + enrolled["device_credential"]}
        device_id = enrolled["device_id"]

        no_consent = client.post("/v1/screen-sessions", headers=owner_headers, json={"device_id": device_id})
        assert no_consent.status_code == 409

        consent = client.post("/v1/device/screen-consents", headers=device_headers, json={
            "platform_session_ref": "media-projection-session-01",
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        })
        assert consent.status_code == 201

        created = client.post("/v1/screen-sessions", headers=owner_headers, json={"device_id": device_id})
        assert created.status_code == 201
        session_id = created.json()["session_id"]
        assert created.json()["state"] == "requested"
        pending = client.get("/v1/device/screen-sessions", headers=device_headers)
        assert pending.status_code == 200
        assert [item["session_id"] for item in pending.json()] == [session_id]
        assert pending.json()[0]["requested_by"] == "test@example.com"

        accepted = client.post(f"/v1/device/screen-sessions/{session_id}/accept", headers=device_headers)
        assert accepted.status_code == 200
        assert accepted.json()["state"] == "active"

        viewer_ticket = client.post(f"/v1/screen-sessions/{session_id}/viewer-ticket", headers=owner_headers)
        device_ticket = client.post(f"/v1/screen-sessions/{session_id}/device-ticket", headers=device_headers)
        assert viewer_ticket.status_code == 200
        assert device_ticket.status_code == 200
        assert viewer_ticket.json()["ticket"] != device_ticket.json()["ticket"]

        created_viewer = client.post("/v1/admins", headers=owner_headers, json={
            "email": "readonly@example.com",
            "password": "Read-only-admin-password-52",
            "role": "viewer"
        })
        assert created_viewer.status_code == 201
        viewer_login = client.post("/v1/auth/login", json={
            "email": "readonly@example.com",
            "password": "Read-only-admin-password-52"
        })
        viewer_headers = {"Authorization": "Bearer " + viewer_login.json()["access_token"]}
        denied = client.post(f"/v1/screen-sessions/{session_id}/viewer-ticket", headers=viewer_headers)
        assert denied.status_code == 403

        security_created = client.post("/v1/admins", headers=owner_headers, json={
            "email": "screen-security@example.com",
            "password": "Screen-security-admin-password-61",
            "role": "security_admin"
        })
        assert security_created.status_code == 201
        security_login = client.post("/v1/auth/login", json={
            "email": "screen-security@example.com",
            "password": "Screen-security-admin-password-61"
        })
        security_headers = {"Authorization": "Bearer " + security_login.json()["access_token"]}
        security_ticket = client.post(f"/v1/screen-sessions/{session_id}/viewer-ticket", headers=security_headers)
        assert security_ticket.status_code == 403  # Not the admin who requested this session.
        assert client.post(f"/v1/screen-sessions/{session_id}/viewer-ticket", headers=owner_headers).status_code == 200

        decline_request = client.post("/v1/screen-sessions", headers=owner_headers, json={"device_id": device_id})
        assert decline_request.status_code == 201
        decline_id = decline_request.json()["session_id"]
        declined = client.post(f"/v1/device/screen-sessions/{decline_id}/end", headers=device_headers)
        assert declined.status_code == 200
        assert declined.json()["state"] == "ended"

        revoked = client.delete("/v1/device/screen-consents/media-projection-session-01", headers=device_headers)
        assert revoked.status_code == 200
        rows = client.get("/v1/screen-sessions", headers=owner_headers)
        assert rows.status_code == 200
        session_row = next(item for item in rows.json() if item["session_id"] == session_id)
        assert session_row["state"] == "revoked"
    finally:
        cleanup(engine, path, old)


def test_device_can_revoke_its_own_enrollment():
    client, owner_token, engine, path, old = make_client(role="owner")
    try:
        owner_headers = {"Authorization": "Bearer " + owner_token}
        invite = client.post("/v1/devices/enrollment-tokens", headers=owner_headers, json={}).json()["enrollment_token"]
        enrolled = client.post("/v1/devices/enroll", json={
            "enrollment_token": invite, "display_name": "Self revoke phone", "platform": "android"
        }).json()
        device_headers = {"Authorization": "Bearer " + enrolled["device_credential"]}
        revoked = client.post("/v1/device/revoke", headers=device_headers)
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
        assert client.post("/v1/device/heartbeat", headers=device_headers).status_code == 401
        rows = client.get("/v1/devices", headers=owner_headers)
        assert rows.status_code == 200
        assert rows.json()[0]["status"] == "revoked"
    finally:
        cleanup(engine, path, old)


def test_admin_managed_dns_firewall_rules_sync_to_enrolled_devices():
    client, owner_token, engine, path, old = make_client(role="owner")
    try:
        owner_headers = {"Authorization": "Bearer " + owner_token}
        invite = client.post("/v1/devices/enrollment-tokens", headers=owner_headers, json={}).json()["enrollment_token"]
        enrolled = client.post("/v1/devices/enroll", json={
            "enrollment_token": invite, "display_name": "DNS rule phone", "platform": "android"
        }).json()
        device_headers = {"Authorization": "Bearer " + enrolled["device_credential"]}

        created = client.post("/v1/firewall/rules", headers=owner_headers, json={
            "domain": "  Bad.Example.  ", "category": "phishing", "note": "test rule"
        })
        assert created.status_code == 201
        rule = created.json()
        assert rule["domain"] == "bad.example"

        duplicate = client.post("/v1/firewall/rules", headers=owner_headers, json={"domain": "bad.example"})
        assert duplicate.status_code == 409
        invalid = client.post("/v1/firewall/rules", headers=owner_headers, json={"domain": "https://bad.example"})
        assert invalid.status_code == 422
        invalid_ip = client.post("/v1/firewall/rules", headers=owner_headers, json={"domain": "1.1.1.1"})
        assert invalid_ip.status_code == 422

        synced = client.get("/v1/device/firewall/rules", headers=device_headers)
        assert synced.status_code == 200
        assert synced.json()["domains"] == ["bad.example"]

        disabled = client.patch(f"/v1/firewall/rules/{rule['id']}", headers=owner_headers, json={"enabled": False})
        assert disabled.status_code == 200
        assert client.get("/v1/device/firewall/rules", headers=device_headers).json()["domains"] == []

        deleted = client.delete(f"/v1/firewall/rules/{rule['id']}", headers=owner_headers)
        assert deleted.status_code == 200
        rows = client.get("/v1/firewall/rules", headers=owner_headers)
        assert rows.status_code == 200
        assert rows.json() == []

        created_viewer = client.post("/v1/admins", headers=owner_headers, json={
            "email": "dns-viewer@example.com",
            "password": "DNS-viewer-password-59",
            "role": "viewer"
        })
        assert created_viewer.status_code == 201
        login = client.post("/v1/auth/login", json={
            "email": "dns-viewer@example.com", "password": "DNS-viewer-password-59"
        })
        viewer_headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        denied = client.post("/v1/firewall/rules", headers=viewer_headers, json={"domain": "blocked.example"})
        assert denied.status_code == 403
    finally:
        cleanup(engine, path, old)
