import os
import tempfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import main
from app.auth import get_db
from app.config import settings
from app.database import Admin, Base
from app.security import hash_password, issue_access_token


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
    client = TestClient(main.app)
    return client, token, engine, path, old_secret


def test_login_and_me():
    client, token, engine, path, old = make_client()
    try:
        response = client.post("/v1/auth/login", json={"email": "test@example.com", "password": "A-long-unique-passphrase-42"})
        assert response.status_code == 200
        assert client.get("/v1/admin/me", headers={"Authorization": "Bearer " + token}).json()["role"] == "owner"
    finally:
        main.app.dependency_overrides.clear()
        settings.jwt_secret = old
        engine.dispose()
        os.unlink(path)


def test_viewer_cannot_list_admins_or_start_screen_session():
    client, token, engine, path, old = make_client(role="viewer")
    try:
        headers = {"Authorization": "Bearer " + token}
        assert client.get("/v1/admins", headers=headers).status_code == 403
        assert client.post("/v1/screen-sessions", headers=headers).status_code == 403
    finally:
        main.app.dependency_overrides.clear()
        settings.jwt_secret = old
        engine.dispose()
        os.unlink(path)


def test_missing_token_rejected():
    client, _, engine, path, old = make_client()
    try:
        assert client.get("/v1/admin/me").status_code == 401
    finally:
        main.app.dependency_overrides.clear()
        settings.jwt_secret = old
        engine.dispose()
        os.unlink(path)
