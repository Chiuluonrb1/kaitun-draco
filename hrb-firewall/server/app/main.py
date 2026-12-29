from datetime import datetime, timedelta, timezone
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import current_admin, get_db, require_roles
from app.config import settings
from app.database import Admin, AdminSession, AuditEvent, LoginAttempt, init_db
from app.policy import Role
from app.security import issue_access_token, verify_access_token, verify_password, verify_totp

app = FastAPI(
    title="HRB Firewall Private API",
    version="0.3.0",
    description="Private API with authenticated admin sessions, revocation, lockout, and server-enforced roles.",
)
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = Field(default=None, pattern=r"^\d{6}$")


@app.on_event("startup")
def startup() -> None:
    settings.validate_for_startup()
    init_db()


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "hrb-firewall-api", "stage": "development"}


@app.post("/v1/auth/login", tags=["auth"])
def login(request: LoginRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    email = request.email.lower()
    now = datetime.now(timezone.utc)
    attempt = db.get(LoginAttempt, email)
    if attempt and attempt.locked_until and attempt.locked_until.replace(tzinfo=timezone.utc) > now:
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
    admin = db.scalar(select(Admin).where(Admin.email == email))
    valid = admin is not None and admin.active and verify_password(request.password, admin.password_hash)
    if valid and admin.mfa_enabled:
        valid = bool(admin.mfa_secret and request.totp_code and verify_totp(admin.mfa_secret, request.totp_code))
    if not valid:
        if attempt is None or (now - attempt.window_started_at.replace(tzinfo=timezone.utc)).total_seconds() > 600:
            attempt = LoginAttempt(email=email, failed_count=0, window_started_at=now)
            db.add(attempt)
        attempt.failed_count += 1
        if attempt.failed_count >= 5:
            attempt.locked_until = now + timedelta(minutes=15)
        db.add(AuditEvent(actor_admin_id=admin.id if admin else None, event_type="admin.login", outcome="denied", details={"reason": "credentials_or_mfa"}))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials or MFA code")
    if not settings.jwt_secret:
        raise HTTPException(status_code=503, detail="Server signing secret is not configured")
    token = issue_access_token(str(admin.id), admin.role, settings.jwt_secret, settings.token_ttl_seconds)
    claims = verify_access_token(token, settings.jwt_secret)
    db.add(AdminSession(
        jti=claims["jti"],
        admin_id=admin.id,
        expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc),
    ))
    if attempt is not None:
        db.delete(attempt)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.login", outcome="success"))
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_in": str(settings.token_ttl_seconds)}


@app.post("/v1/auth/logout", tags=["auth"])
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    admin: Admin = Depends(current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    claims = verify_access_token(credentials.credentials, settings.jwt_secret)
    session = db.scalar(select(AdminSession).where(AdminSession.jti == claims["jti"]))
    if session:
        session.revoked_at = datetime.now(timezone.utc)
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.logout", outcome="success"))
        db.commit()
    return {"status": "logged_out"}


@app.get("/v1/admin/me", tags=["auth"])
def whoami(admin: Admin = Depends(current_admin)) -> dict[str, str]:
    return {"id": str(admin.id), "email": admin.email, "role": admin.role}


@app.get("/v1/admins", tags=["admins"])
def list_admins(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    return [
        {"id": str(item.id), "email": item.email, "role": item.role, "active": str(item.active).lower()}
        for item in db.scalars(select(Admin).order_by(Admin.id)).all()
    ]


@app.post("/v1/screen-sessions", tags=["screen"])
def create_screen_session(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
) -> None:
    raise HTTPException(
        status_code=501,
        detail="Screen sessions remain disabled until device-side OS consent, device attestation, encrypted signaling, and audit enforcement are integrated.",
    )


@app.post("/v1/scans", tags=["scanning"])
def submit_scan(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
) -> None:
    raise HTTPException(
        status_code=501,
        detail="Scan ingestion remains disabled until authenticated device enrollment and signed scan-result validation are implemented.",
    )
