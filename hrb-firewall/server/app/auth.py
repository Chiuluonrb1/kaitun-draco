import hashlib
import hmac
from datetime import datetime, timezone
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Admin, AdminSession, Device, SessionLocal
from app.policy import Role
from app.security import verify_access_token

bearer = HTTPBearer(auto_error=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Admin:
    if credentials is None or not settings.jwt_secret:
        raise HTTPException(status_code=401, detail="Authentication required")
    claims = verify_access_token(credentials.credentials, settings.jwt_secret)
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    try:
        admin_id = int(claims["sub"])
        jti = claims["jti"]
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid access token subject")
    session = db.scalar(select(AdminSession).where(AdminSession.jti == jti))
    now = datetime.now(timezone.utc)
    if session is None or session.revoked_at is not None or session.expires_at.replace(tzinfo=timezone.utc) <= now:
        raise HTTPException(status_code=401, detail="Session is revoked or expired")
    admin = db.get(Admin, admin_id)
    if session.admin_id != admin_id or admin is None or not admin.active or admin.role != claims.get("role"):
        raise HTTPException(status_code=401, detail="Admin account is inactive or changed")
    return admin


def current_device(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Device:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Device authentication required")
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    device = db.scalar(select(Device).where(Device.credential_digest == digest))
    if device is None or device.revoked_at is not None or not hmac.compare_digest(device.credential_digest, digest):
        raise HTTPException(status_code=401, detail="Invalid or revoked device credential")
    return device


def require_roles(*roles: Role):
    def dependency(admin: Admin = Depends(current_admin)) -> Admin:
        if Role(admin.role) not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permission")
        return admin
    return dependency
