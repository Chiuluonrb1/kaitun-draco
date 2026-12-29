from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import current_admin, get_db, require_roles
from app.config import settings
from app.database import Admin, AuditEvent, init_db
from app.policy import Role
from app.security import issue_access_token, verify_password, verify_totp

app = FastAPI(
    title="HRB Firewall Private API",
    version="0.2.0",
    description="Private development API with authenticated admin sessions and server-enforced roles.",
)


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
    admin = db.scalar(select(Admin).where(Admin.email == request.email.lower()))
    if admin is None or not admin.active or not verify_password(request.password, admin.password_hash):
        db.add(AuditEvent(event_type="admin.login", outcome="denied", details={"email": request.email.lower()}))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if admin.mfa_enabled:
        if not admin.mfa_secret or not request.totp_code or not verify_totp(admin.mfa_secret, request.totp_code):
            db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.login", outcome="denied", details={"reason": "mfa"}))
            db.commit()
            raise HTTPException(status_code=401, detail="MFA verification required")
    if not settings.jwt_secret:
        raise HTTPException(status_code=503, detail="Server signing secret is not configured")
    token = issue_access_token(str(admin.id), admin.role, settings.jwt_secret, settings.token_ttl_seconds)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.login", outcome="success"))
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_in": str(settings.token_ttl_seconds)}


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
