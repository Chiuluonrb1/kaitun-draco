from datetime import datetime, timedelta, timezone
import asyncio
import ipaddress
import json
import re
from hashlib import sha256
import secrets
import uuid
from typing import Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import current_admin, current_device, get_db, require_roles
from app.config import settings
from app.database import Admin, AdminSession, AuditEvent, Device, EnrollmentToken, FirewallRule, LoginAttempt, ScanResult, ScreenConsent, ScreenSession, ScreenTicket, init_db
from app.policy import Role
from app.security import decrypt_mfa_secret, encrypt_mfa_secret, generate_totp_secret, hash_password, issue_access_token, verify_access_token, verify_password, verify_totp

app = FastAPI(
    title="HRB Firewall Private API",
    version="0.4.0",
    description="Private API with authenticated admin sessions, revocation, lockout, audit events, and server-enforced roles.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[item.strip() for item in settings.cors_origins.split(",") if item.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = Field(default=None, pattern=r"^\d{6}$")


class AdminCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    role: Literal["super_admin", "security_admin", "viewer"]


class AdminStatusRequest(BaseModel):
    active: bool


class MFAConfirmRequest(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class MFADisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(pattern=r"^\d{6}$")


class EnrollmentTokenRequest(BaseModel):
    expires_minutes: int = Field(default=15, ge=5, le=60)


class DeviceEnrollRequest(BaseModel):
    enrollment_token: str = Field(min_length=32, max_length=128)
    display_name: str = Field(min_length=1, max_length=120)
    platform: Literal["android", "ios"]
    app_version: str | None = Field(default=None, max_length=40)


class ScanFindingPayload(BaseModel):
    package_name: str = Field(min_length=1, max_length=255)
    app_label: str = Field(min_length=1, max_length=160)
    apk_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    file_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    signer_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    risk: Literal["low", "medium", "high", "unknown"]
    reasons: list[str] = Field(default_factory=list, max_length=20)


class ScanSubmission(BaseModel):
    scan_type: Literal["quick", "deep"]
    engine_version: str = Field(min_length=1, max_length=40)
    definition_version: str = Field(default="local-heuristics", max_length=40)
    completed_at: datetime
    findings: list[ScanFindingPayload] = Field(max_length=5000)



class FirewallRuleRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    category: Literal["malware", "phishing", "tracking", "manual"] = "manual"
    note: str = Field(default="", max_length=240)


class FirewallRuleUpdate(BaseModel):
    enabled: bool

class ScreenConsentRequest(BaseModel):
    platform_session_ref: str = Field(min_length=12, max_length=128)
    expires_at: datetime


class ScreenSessionRequest(BaseModel):
    device_id: str = Field(min_length=36, max_length=36)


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
        try:
            valid = bool(admin.mfa_secret and request.totp_code and verify_totp(decrypt_mfa_secret(admin.mfa_secret), request.totp_code))
        except (ValueError, RuntimeError):
            valid = False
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



@app.post("/v1/auth/mfa/setup", tags=["auth"])
def setup_mfa(
    admin: Admin = Depends(current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if admin.mfa_enabled:
        raise HTTPException(status_code=409, detail="MFA is already enabled")
    if len(settings.encryption_key.encode()) < 32:
        raise HTTPException(status_code=503, detail="MFA encryption key is not configured")
    secret = generate_totp_secret()
    admin.mfa_pending_secret = encrypt_mfa_secret(secret)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_setup_started", outcome="success"))
    db.commit()
    label = quote("HRB Firewall:" + admin.email)
    issuer = quote("HRB Firewall")
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30"
    return {"secret": secret, "otpauth_uri": uri}


@app.post("/v1/auth/mfa/confirm", tags=["auth"])
def confirm_mfa(
    request: MFAConfirmRequest,
    admin: Admin = Depends(current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not admin.mfa_pending_secret:
        raise HTTPException(status_code=409, detail="Start MFA setup first")
    secret = decrypt_mfa_secret(admin.mfa_pending_secret)
    key = f"mfa:{admin.id}"
    attempt = db.get(LoginAttempt, key)
    now = datetime.now(timezone.utc)
    if attempt and attempt.locked_until and attempt.locked_until.replace(tzinfo=timezone.utc) > now:
        raise HTTPException(status_code=429, detail="Too many MFA attempts. Try again later.")
    if not verify_totp(secret, request.code):
        if attempt is None or (now - attempt.window_started_at.replace(tzinfo=timezone.utc)).total_seconds() > 600:
            attempt = LoginAttempt(email=key, failed_count=0, window_started_at=now)
            db.add(attempt)
        attempt.failed_count += 1
        if attempt.failed_count >= 5:
            attempt.locked_until = now + timedelta(minutes=15)
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_setup_confirm", outcome="denied"))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid MFA code")
    if attempt is not None:
        db.delete(attempt)
    admin.mfa_secret = admin.mfa_pending_secret
    admin.mfa_pending_secret = None
    admin.mfa_enabled = True
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_enabled", outcome="success"))
    db.commit()
    return {"status": "mfa_enabled"}


@app.post("/v1/auth/mfa/disable", tags=["auth"])
def disable_mfa(
    request: MFADisableRequest,
    admin: Admin = Depends(current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not admin.mfa_enabled or not admin.mfa_secret:
        raise HTTPException(status_code=409, detail="MFA is not enabled")
    if not verify_password(request.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Invalid password")
    secret = decrypt_mfa_secret(admin.mfa_secret)
    key = f"mfa:{admin.id}"
    attempt = db.get(LoginAttempt, key)
    now = datetime.now(timezone.utc)
    if attempt and attempt.locked_until and attempt.locked_until.replace(tzinfo=timezone.utc) > now:
        raise HTTPException(status_code=429, detail="Too many MFA attempts. Try again later.")
    if not verify_totp(secret, request.code):
        if attempt is None or (now - attempt.window_started_at.replace(tzinfo=timezone.utc)).total_seconds() > 600:
            attempt = LoginAttempt(email=key, failed_count=0, window_started_at=now)
            db.add(attempt)
        attempt.failed_count += 1
        if attempt.failed_count >= 5:
            attempt.locked_until = now + timedelta(minutes=15)
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_disable", outcome="denied"))
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid MFA code")
    if attempt is not None:
        db.delete(attempt)
    admin.mfa_enabled = False
    admin.mfa_secret = None
    admin.mfa_pending_secret = None
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_disabled", outcome="success"))
    db.commit()
    return {"status": "mfa_disabled"}

@app.get("/v1/admin/me", tags=["auth"])
def whoami(admin: Admin = Depends(current_admin)) -> dict[str, str | bool]:
    return {"id": str(admin.id), "email": admin.email, "role": admin.role, "mfa_enabled": admin.mfa_enabled}


@app.get("/v1/admins", tags=["admins"])
def list_admins(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    return [
        {"id": str(item.id), "email": item.email, "role": item.role, "active": str(item.active).lower(), "mfa_enabled": str(item.mfa_enabled).lower()}
        for item in db.scalars(select(Admin).order_by(Admin.id)).all()
    ]


@app.post("/v1/admins", status_code=201, tags=["admins"])
def create_admin(
    request: AdminCreateRequest,
    owner: Admin = Depends(require_roles(Role.OWNER)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    email = request.email.lower()
    if db.scalar(select(Admin.id).where(Admin.email == email)) is not None:
        raise HTTPException(status_code=409, detail="Admin email already exists")
    item = Admin(email=email, password_hash=hash_password(request.password), role=request.role, active=True)
    db.add(item)
    db.flush()
    db.add(AuditEvent(actor_admin_id=owner.id, event_type="admin.created", outcome="success", details={"target_admin_id": item.id, "role": item.role}))
    db.commit()
    return {"id": str(item.id), "email": item.email, "role": item.role, "active": "true"}


@app.patch("/v1/admins/{admin_id}", tags=["admins"])
def set_admin_status(
    admin_id: int,
    request: AdminStatusRequest,
    owner: Admin = Depends(require_roles(Role.OWNER)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    target = db.get(Admin, admin_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Admin not found")
    if target.id == owner.id and not request.active:
        raise HTTPException(status_code=400, detail="Owner cannot deactivate their own account")
    if target.role == Role.OWNER and not request.active:
        active_owners = db.scalar(select(func.count()).select_from(Admin).where(Admin.role == Role.OWNER, Admin.active.is_(True))) or 0
        if active_owners <= 1:
            raise HTTPException(status_code=409, detail="Cannot deactivate the last active Owner")
    target.active = request.active
    if not request.active:
        sessions = db.scalars(select(AdminSession).where(AdminSession.admin_id == target.id, AdminSession.revoked_at.is_(None))).all()
        for session in sessions:
            session.revoked_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_admin_id=owner.id, event_type="admin.status_changed", outcome="success", details={"target_admin_id": target.id, "active": target.active}))
    db.commit()
    return {"id": str(target.id), "active": str(target.active).lower()}



@app.post("/v1/admins/{admin_id}/mfa/reset", tags=["admins"])
def reset_admin_mfa(
    admin_id: int,
    owner: Admin = Depends(require_roles(Role.OWNER)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if admin_id == owner.id:
        raise HTTPException(status_code=400, detail="Owner cannot reset their own MFA through this endpoint")
    target = db.get(Admin, admin_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Admin not found")
    target.mfa_enabled = False
    target.mfa_secret = None
    target.mfa_pending_secret = None
    sessions = db.scalars(select(AdminSession).where(AdminSession.admin_id == target.id, AdminSession.revoked_at.is_(None))).all()
    now = datetime.now(timezone.utc)
    for session in sessions:
        session.revoked_at = now
    db.add(AuditEvent(actor_admin_id=owner.id, event_type="admin.mfa_reset", outcome="success", details={"target_admin_id": target.id}))
    db.commit()
    return {"status": "mfa_reset", "admin_id": str(target.id)}

@app.get("/v1/audit", tags=["audit"])
def list_audit_events(
    limit: int = 50,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> list[dict]:
    bounded_limit = max(1, min(limit, 200))
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(bounded_limit)).all()
    return [
        {"id": event.id, "actor_admin_id": event.actor_admin_id, "event_type": event.event_type,
         "outcome": event.outcome, "details": event.details, "created_at": event.created_at.isoformat()}
        for event in events
    ]



@app.post("/v1/devices/enrollment-tokens", status_code=201, tags=["devices"])
def create_enrollment_token(
    request: EnrollmentTokenRequest,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    item = EnrollmentToken(
        id=str(uuid.uuid4()),
        token_digest=sha256(raw_token.encode()).hexdigest(),
        created_by_admin_id=admin.id,
        expires_at=now + timedelta(minutes=request.expires_minutes),
    )
    db.add(item)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="device.enrollment_token_created", outcome="success"))
    db.commit()
    return {"enrollment_token": raw_token, "expires_at": item.expires_at.isoformat()}


@app.post("/v1/devices/enroll", status_code=201, tags=["devices"])
def enroll_device(request: DeviceEnrollRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    digest = sha256(request.enrollment_token.encode()).hexdigest()
    invite = db.scalar(select(EnrollmentToken).where(EnrollmentToken.token_digest == digest).with_for_update())
    now = datetime.now(timezone.utc)
    if invite is None or invite.used_at is not None or invite.expires_at.replace(tzinfo=timezone.utc) <= now:
        raise HTTPException(status_code=401, detail="Enrollment token is invalid, expired, or already used")
    raw_credential = secrets.token_urlsafe(48)
    device = Device(
        id=str(uuid.uuid4()),
        display_name=request.display_name,
        platform=request.platform,
        app_version=request.app_version,
        credential_digest=sha256(raw_credential.encode()).hexdigest(),
        created_by_admin_id=invite.created_by_admin_id,
        enrolled_at=now,
    )
    invite.used_at = now
    db.add(device)
    db.add(AuditEvent(actor_admin_id=invite.created_by_admin_id, event_type="device.enrolled", outcome="success", details={"device_id": device.id, "platform": device.platform}))
    db.commit()
    return {"device_id": device.id, "device_credential": raw_credential, "status": "enrolled"}


@app.get("/v1/devices", tags=["devices"])
def list_devices(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> list[dict[str, str | None]]:
    devices = db.scalars(select(Device).order_by(Device.enrolled_at.desc())).all()
    return [
        {"id": item.id, "display_name": item.display_name, "platform": item.platform,
         "app_version": item.app_version, "status": "revoked" if item.revoked_at else "active",
         "last_seen_at": item.last_seen_at.isoformat() if item.last_seen_at else None}
        for item in devices
    ]


@app.delete("/v1/devices/{device_id}", tags=["devices"])
def revoke_device(
    device_id: str,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if device.revoked_at is None:
        device.revoked_at = datetime.now(timezone.utc)
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="device.revoked", outcome="success", details={"device_id": device.id}))
        db.commit()
    return {"device_id": device.id, "status": "revoked"}




DOMAIN_RULE_PATTERN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


@app.get("/v1/firewall/rules", tags=["firewall"])
def list_firewall_rules(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rules = db.scalars(select(FirewallRule).order_by(FirewallRule.domain.asc())).all()
    return [{
        "id": item.id,
        "domain": item.domain,
        "category": item.category,
        "note": item.note,
        "enabled": item.enabled,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
    } for item in rules]


@app.post("/v1/firewall/rules", status_code=201, tags=["firewall"])
def create_firewall_rule(
    request: FirewallRuleRequest,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    domain = request.domain.strip().rstrip(".").lower()
    if not DOMAIN_RULE_PATTERN.fullmatch(domain):
        raise HTTPException(status_code=422, detail="Enter a valid DNS domain without wildcard, URL, or IP address")
    try:
        ipaddress.ip_address(domain)
        raise HTTPException(status_code=422, detail="IP addresses are not accepted as domain rules")
    except ValueError:
        pass
    if db.scalar(select(FirewallRule.id).where(FirewallRule.domain == domain)) is not None:
        raise HTTPException(status_code=409, detail="A rule for this domain already exists")
    now = datetime.now(timezone.utc)
    item = FirewallRule(
        id=str(uuid.uuid4()), domain=domain, category=request.category,
        note=request.note.strip(), enabled=True, created_by=admin.id,
        created_at=now, updated_at=now
    )
    db.add(item)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="firewall.rule_created", outcome="success", details={"domain": domain, "category": request.category}))
    db.commit()
    return {"id": item.id, "domain": item.domain, "category": item.category, "note": item.note, "enabled": item.enabled}


@app.patch("/v1/firewall/rules/{rule_id}", tags=["firewall"])
def update_firewall_rule(
    rule_id: str,
    request: FirewallRuleUpdate,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    item = db.get(FirewallRule, rule_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Firewall rule not found")
    item.enabled = request.enabled
    item.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="firewall.rule_updated", outcome="success", details={"domain": item.domain, "enabled": item.enabled}))
    db.commit()
    return {"id": item.id, "domain": item.domain, "enabled": item.enabled}


@app.delete("/v1/firewall/rules/{rule_id}", tags=["firewall"])
def delete_firewall_rule(
    rule_id: str,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    item = db.get(FirewallRule, rule_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Firewall rule not found")
    domain = item.domain
    db.delete(item)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="firewall.rule_deleted", outcome="success", details={"domain": domain}))
    db.commit()
    return {"status": "deleted", "domain": domain}


@app.get("/v1/device/firewall/rules", tags=["firewall"])
def get_device_firewall_rules(
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    rules = db.scalars(select(FirewallRule).where(FirewallRule.enabled.is_(True)).order_by(FirewallRule.domain.asc())).all()
    latest = max((item.updated_at for item in rules), default=None)
    return {
        "version": latest.isoformat() if latest else "",
        "domains": [item.domain for item in rules],
    }


@app.post("/v1/device/revoke", tags=["devices"])
async def revoke_own_device(
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    device.revoked_at = now
    consents = db.scalars(select(ScreenConsent).where(
        ScreenConsent.device_id == device.id,
        ScreenConsent.revoked_at.is_(None)
    )).all()
    for consent in consents:
        consent.revoked_at = now
    sessions = db.scalars(select(ScreenSession).where(
        ScreenSession.device_id == device.id,
        ScreenSession.state.in_(["requested", "active"])
    )).all()
    for session in sessions:
        session.state = "revoked"
        session.ended_at = now
    db.add(AuditEvent(event_type="device.self_revoked", outcome="success", details={"device_id": device.id}))
    db.commit()
    for session in sessions:
        await _terminate_screen_connections(session.id, "device_revoked")
    return {"device_id": device.id, "status": "revoked"}

@app.post("/v1/device/heartbeat", tags=["devices"])
def device_heartbeat(
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    device.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return {"device_id": device.id, "status": "connected", "server_time": device.last_seen_at.isoformat()}


screen_connections: dict[str, dict[str, WebSocket]] = {}
screen_connections_lock = asyncio.Lock()


def _active_screen_consent(db: Session, device_id: str, now: datetime) -> ScreenConsent | None:
    return db.scalar(
        select(ScreenConsent)
        .where(
            ScreenConsent.device_id == device_id,
            ScreenConsent.revoked_at.is_(None),
            ScreenConsent.expires_at > now,
        )
        .order_by(ScreenConsent.consented_at.desc())
    )


async def _terminate_screen_connections(session_id: str, reason: str) -> None:
    async with screen_connections_lock:
        peers = screen_connections.pop(session_id, {})
    for peer in peers.values():
        try:
            await peer.send_json({"type": "end", "reason": reason})
            await peer.close(code=1000)
        except Exception:
            pass


@app.post("/v1/device/screen-consents", status_code=201, tags=["screen"])
def register_screen_consent(
    request: ScreenConsentRequest,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    expiry = request.expires_at
    if expiry.tzinfo is None or expiry <= now or expiry > now + timedelta(minutes=15):
        raise HTTPException(status_code=422, detail="Screen consent expiry must be within the next 15 minutes and include a timezone")
    existing = db.scalar(select(ScreenConsent).where(
        ScreenConsent.device_id == device.id,
        ScreenConsent.platform_session_ref == request.platform_session_ref
    ))
    if existing is not None:
        raise HTTPException(status_code=409, detail="This platform consent reference was already used")
    active_consents = db.scalars(select(ScreenConsent).where(
        ScreenConsent.device_id == device.id,
        ScreenConsent.revoked_at.is_(None)
    )).all()
    for consent in active_consents:
        consent.revoked_at = now
    consent = ScreenConsent(
        id=str(uuid.uuid4()),
        device_id=device.id,
        platform_session_ref=request.platform_session_ref,
        consented_at=now,
        expires_at=expiry,
    )
    db.add(consent)
    db.add(AuditEvent(event_type="device.screen_consent_started", outcome="success", details={"device_id": device.id, "consent_id": consent.id}))
    db.commit()
    return {"consent_id": consent.id, "status": "consent_registered", "expires_at": expiry.isoformat()}


@app.delete("/v1/device/screen-consents/{platform_session_ref}", tags=["screen"])
async def revoke_screen_consent(
    platform_session_ref: str,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    consent = db.scalar(select(ScreenConsent).where(
        ScreenConsent.device_id == device.id,
        ScreenConsent.platform_session_ref == platform_session_ref
    ))
    if consent is None:
        raise HTTPException(status_code=404, detail="Screen consent not found")
    now = datetime.now(timezone.utc)
    consent.revoked_at = now
    sessions = db.scalars(select(ScreenSession).where(
        ScreenSession.consent_id == consent.id,
        ScreenSession.state.in_(["requested", "active"])
    )).all()
    for item in sessions:
        item.state = "revoked"
        item.ended_at = now
    db.add(AuditEvent(event_type="device.screen_consent_revoked", outcome="success", details={"device_id": device.id, "consent_id": consent.id}))
    db.commit()
    for item in sessions:
        await _terminate_screen_connections(item.id, "device_consent_revoked")
    return {"status": "consent_revoked"}


@app.post("/v1/screen-sessions", status_code=201, tags=["screen"])
def create_screen_session(
    request: ScreenSessionRequest,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    device = db.get(Device, request.device_id)
    if device is None or device.revoked_at is not None:
        raise HTTPException(status_code=404, detail="Active device not found")
    now = datetime.now(timezone.utc)
    consent = _active_screen_consent(db, device.id, now)
    if consent is None:
        raise HTTPException(status_code=409, detail="Device has no active user-approved OS screen-capture consent")
    session = ScreenSession(
        id=str(uuid.uuid4()),
        device_id=device.id,
        admin_id=admin.id,
        consent_id=consent.id,
        state="requested",
    )
    db.add(session)
    db.add(AuditEvent(actor_admin_id=admin.id, event_type="screen.session_requested", outcome="success", details={"session_id": session.id, "device_id": device.id}))
    db.commit()
    return {"session_id": session.id, "state": session.state, "device_id": device.id, "consent_expires_at": consent.expires_at.isoformat()}



@app.get("/v1/device/screen-sessions", tags=["screen"])
def list_device_screen_requests(
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    now = datetime.now(timezone.utc)
    sessions = db.scalars(select(ScreenSession).where(
        ScreenSession.device_id == device.id,
        ScreenSession.state == "requested"
    ).order_by(ScreenSession.created_at.asc()).limit(20)).all()
    output: list[dict[str, str]] = []
    for item in sessions:
        consent = db.get(ScreenConsent, item.consent_id)
        if consent is None or consent.revoked_at is not None or consent.expires_at.replace(tzinfo=timezone.utc) <= now:
            item.state = "expired"
            item.ended_at = now
            continue
        requester = db.get(Admin, item.admin_id)
        output.append({
            "session_id": item.id,
            "state": item.state,
            "requested_by": requester.email if requester and requester.active else "Admin không còn hoạt động",
            "requested_at": item.created_at.isoformat(),
            "consent_expires_at": consent.expires_at.isoformat(),
        })
    db.commit()
    return output


@app.post("/v1/device/screen-sessions/{session_id}/accept", tags=["screen"])
def accept_screen_session(
    session_id: str,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session = db.get(ScreenSession, session_id)
    if session is None or session.device_id != device.id:
        raise HTTPException(status_code=404, detail="Screen session not found for this device")
    if session.state != "requested":
        raise HTTPException(status_code=409, detail="Screen session is not awaiting device approval")
    consent = db.get(ScreenConsent, session.consent_id)
    now = datetime.now(timezone.utc)
    if consent is None or consent.revoked_at is not None or consent.expires_at.replace(tzinfo=timezone.utc) <= now:
        session.state = "revoked"
        session.ended_at = now
        db.commit()
        raise HTTPException(status_code=409, detail="Device screen consent has expired or been revoked")
    session.state = "active"
    session.started_at = now
    db.add(AuditEvent(event_type="device.screen_session_accepted", outcome="success", details={"session_id": session.id, "device_id": device.id}))
    db.commit()
    return {"session_id": session.id, "state": session.state}


@app.post("/v1/device/screen-sessions/{session_id}/end", tags=["screen"])
async def device_end_screen_session(
    session_id: str,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session = db.get(ScreenSession, session_id)
    if session is None or session.device_id != device.id:
        raise HTTPException(status_code=404, detail="Screen session not found for this device")
    if session.state in {"requested", "active"}:
        session.state = "ended"
        session.ended_at = datetime.now(timezone.utc)
        db.add(AuditEvent(event_type="device.screen_session_ended", outcome="success", details={"session_id": session.id}))
        db.commit()
        await _terminate_screen_connections(session.id, "device_ended")
    return {"session_id": session.id, "state": session.state}


@app.post("/v1/screen-sessions/{session_id}/end", tags=["screen"])
async def admin_end_screen_session(
    session_id: str,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session = db.get(ScreenSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Screen session not found")
    if admin.role != Role.OWNER and session.admin_id != admin.id:
        raise HTTPException(status_code=403, detail="Only the requesting admin or Owner can end this session")
    if session.state in {"requested", "active"}:
        session.state = "ended"
        session.ended_at = datetime.now(timezone.utc)
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="screen.session_ended", outcome="success", details={"session_id": session.id}))
        db.commit()
        await _terminate_screen_connections(session.id, "admin_ended")
    return {"session_id": session.id, "state": session.state}


@app.post("/v1/screen-sessions/{session_id}/viewer-ticket", tags=["screen"])
def create_viewer_ticket(
    session_id: str,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session = db.get(ScreenSession, session_id)
    if session is None or session.state != "active":
        raise HTTPException(status_code=409, detail="Screen session is not active")
    if admin.role != Role.OWNER and session.admin_id != admin.id:
        raise HTTPException(status_code=403, detail="Only the requesting admin or Owner can view this session")
    consent = db.get(ScreenConsent, session.consent_id)
    now = datetime.now(timezone.utc)
    if consent is None or consent.revoked_at is not None or consent.expires_at.replace(tzinfo=timezone.utc) <= now:
        raise HTTPException(status_code=409, detail="Device consent is no longer active")
    raw = secrets.token_urlsafe(32)
    ticket = ScreenTicket(
        id=str(uuid.uuid4()), session_id=session.id, audience="viewer",
        admin_id=admin.id, token_digest=sha256(raw.encode()).hexdigest(),
        expires_at=now + timedelta(seconds=30)
    )
    db.add(ticket)
    db.commit()
    return {"ticket": raw, "expires_in": "30"}


@app.post("/v1/screen-sessions/{session_id}/device-ticket", tags=["screen"])
def create_device_ticket(
    session_id: str,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session = db.get(ScreenSession, session_id)
    if session is None or session.device_id != device.id or session.state != "active":
        raise HTTPException(status_code=409, detail="No active screen session for this device")
    consent = db.get(ScreenConsent, session.consent_id)
    now = datetime.now(timezone.utc)
    if consent is None or consent.revoked_at is not None or consent.expires_at.replace(tzinfo=timezone.utc) <= now:
        raise HTTPException(status_code=409, detail="Device consent is no longer active")
    raw = secrets.token_urlsafe(32)
    ticket = ScreenTicket(
        id=str(uuid.uuid4()), session_id=session.id, audience="device",
        device_id=device.id, token_digest=sha256(raw.encode()).hexdigest(),
        expires_at=now + timedelta(seconds=30)
    )
    db.add(ticket)
    db.commit()
    return {"ticket": raw, "expires_in": "30"}


@app.get("/v1/screen-sessions", tags=["screen"])
async def list_screen_sessions(
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    sessions = db.scalars(select(ScreenSession).order_by(ScreenSession.created_at.desc()).limit(100)).all()
    now = datetime.now(timezone.utc)
    changed: list[tuple[str, str]] = []
    output = []
    for item in sessions:
        device = db.get(Device, item.device_id)
        if item.state in {"requested", "active"}:
            consent = db.get(ScreenConsent, item.consent_id)
            if device is None or device.revoked_at is not None or consent is None or consent.revoked_at is not None:
                item.state = "revoked"
                item.ended_at = now
                changed.append((item.id, "consent_or_device_revoked"))
            elif consent.expires_at.replace(tzinfo=timezone.utc) <= now:
                item.state = "expired"
                item.ended_at = now
                changed.append((item.id, "consent_expired"))
        output.append({
            "session_id": item.id,
            "device_id": item.device_id,
            "device_name": device.display_name if device else "Unknown",
            "state": item.state,
            "created_at": item.created_at.isoformat(),
            "started_at": item.started_at.isoformat() if item.started_at else "",
            "ended_at": item.ended_at.isoformat() if item.ended_at else "",
        })
    if changed:
        db.commit()
        for session_id, reason in changed:
            await _terminate_screen_connections(session_id, reason)
    return output


@app.websocket("/v1/ws/screen/{session_id}")
async def screen_signaling(
    websocket: WebSocket,
    session_id: str,
    ticket: str,
    db: Session = Depends(get_db),
):
    role = ""
    digest = sha256(ticket.encode()).hexdigest()
    ticket_row = db.scalar(select(ScreenTicket).where(ScreenTicket.token_digest == digest))
    session = db.get(ScreenSession, session_id)
    now = datetime.now(timezone.utc)
    if ticket_row is None or ticket_row.session_id != session_id or ticket_row.used_at is not None or ticket_row.expires_at.replace(tzinfo=timezone.utc) <= now:
        await websocket.close(code=4401)
        return
    if session is None or session.state != "active":
        await websocket.close(code=4409)
        return
    consent = db.get(ScreenConsent, session.consent_id)
    if consent is None or consent.revoked_at is not None or consent.expires_at.replace(tzinfo=timezone.utc) <= now:
        await websocket.close(code=4403)
        return
    role = ticket_row.audience
    if role == "viewer":
        admin = db.get(Admin, ticket_row.admin_id) if ticket_row.admin_id else None
        if admin is None or not admin.active or admin.role not in {Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN} or (admin.role != Role.OWNER and admin.id != session.admin_id):
            await websocket.close(code=4403)
            return
    elif role == "device":
        device = db.get(Device, ticket_row.device_id) if ticket_row.device_id else None
        if device is None or device.id != session.device_id or device.revoked_at is not None:
            await websocket.close(code=4403)
            return
    else:
        await websocket.close(code=4403)
        return
    ticket_row.used_at = now
    db.commit()

    await websocket.accept()
    other_role = "device" if role == "viewer" else "viewer"
    async with screen_connections_lock:
        peers = screen_connections.setdefault(session_id, {})
        if role in peers:
            await websocket.close(code=4409)
            return
        peers[role] = websocket
        other = peers.get(other_role)
    await websocket.send_json({"type": "ready", "role": role})
    if other is not None:
        try:
            await other.send_json({"type": "peer_ready"})
            await websocket.send_json({"type": "peer_ready"})
        except Exception:
            pass

    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw) > 65536:
                await websocket.close(code=4400)
                break
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.close(code=4400)
                break
            kind = message.get("type") if isinstance(message, dict) else None
            allowed_messages = {"offer", "answer", "ice_candidate", "renegotiate", "end"}
            if kind not in allowed_messages:
                await websocket.close(code=4400)
                break
            if role == "viewer" and kind not in {"offer", "ice_candidate", "renegotiate", "end"}:
                await websocket.close(code=4403)
                break
            if role == "device" and kind not in {"answer", "ice_candidate", "renegotiate", "end"}:
                await websocket.close(code=4403)
                break
            async with screen_connections_lock:
                peer = screen_connections.get(session_id, {}).get(other_role)
            if peer is not None:
                await peer.send_text(raw)
            if kind == "end":
                break
    except WebSocketDisconnect:
        pass
    finally:
        async with screen_connections_lock:
            peers = screen_connections.get(session_id, {})
            peers.pop(role, None)
            peer = peers.get(other_role)
            if not peers:
                screen_connections.pop(session_id, None)
        if peer is not None:
            try:
                await peer.send_json({"type": "peer_disconnected"})
                await peer.close(code=1000)
            except Exception:
                pass
        current = db.get(ScreenSession, session_id)
        if current is not None and current.state == "active":
            current.state = "ended"
            current.ended_at = datetime.now(timezone.utc)
            db.add(AuditEvent(event_type="screen.signaling_disconnected", outcome="success", details={"session_id": session_id, "role": role}))
            db.commit()


@app.post("/v1/scans", status_code=201, tags=["scanning"])
def submit_scan(
    request: ScanSubmission,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
) -> dict[str, str | int]:
    summary = {
        "scanned": len(request.findings),
        "high_risk": sum(1 for item in request.findings if item.risk == "high"),
        "medium_risk": sum(1 for item in request.findings if item.risk == "medium"),
        "partial": sum(1 for item in request.findings if item.apk_sha256 is None),
        "findings": [item.model_dump() for item in request.findings],
    }
    result = ScanResult(
        id=str(uuid.uuid4()),
        device_id=device.id,
        scan_type=request.scan_type,
        engine_version=request.engine_version,
        definition_version=request.definition_version,
        summary=summary,
        completed_at=request.completed_at,
    )
    db.add(result)
    db.add(AuditEvent(event_type="device.scan_received", outcome="success", details={"device_id": device.id, "scan_id": result.id, "scan_type": request.scan_type}))
    db.commit()
    return {"scan_id": result.id, "device_id": device.id, "status": "received", "scanned": len(request.findings)}


@app.get("/v1/devices/{device_id}/scans", tags=["scanning"])
def list_device_scans(
    device_id: str,
    limit: int = 20,
    admin: Admin = Depends(require_roles(Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER)),
    db: Session = Depends(get_db),
) -> list[dict]:
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device not found")
    bounded_limit = max(1, min(limit, 100))
    results = db.scalars(
        select(ScanResult).where(ScanResult.device_id == device_id)
        .order_by(ScanResult.completed_at.desc()).limit(bounded_limit)
    ).all()
    return [
        {"id": item.id, "scan_type": item.scan_type, "engine_version": item.engine_version,
         "definition_version": item.definition_version, "summary": item.summary,
         "completed_at": item.completed_at.isoformat(), "received_at": item.received_at.isoformat()}
        for item in results
    ]
