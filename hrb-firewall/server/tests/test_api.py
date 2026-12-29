import os
import tempfile
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
    old_secret = settings.jwt_secret
    settings.jwt_secret = "test-secret-that-is-long-enough-for-hmac-256"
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
    settings.jwt_secret = old_secret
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


def test_authorized_screen_and_scan_routes_are_still_disabled():
    client, token, engine, path, old = make_client(role="owner")
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.post("/v1/screen-sessions", headers=headers).status_code == 501
        assert client.post("/v1/scans", headers=headers).status_code == 501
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
