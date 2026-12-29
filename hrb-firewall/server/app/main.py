from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.config import settings
from app.policy import Role, allowed

app = FastAPI(
    title="HRB Firewall Private API",
    version="0.1.0",
    description="Development foundation. Sensitive operations remain disabled until secure identity and device consent are implemented.",
)


class PolicyCheck(BaseModel):
    role: Role
    permission: str


@app.on_event("startup")
def validate_configuration() -> None:
    settings.validate_for_startup()


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "hrb-firewall-api", "stage": "development"}


@app.post("/v1/policy/check", tags=["security"])
def check_policy(request: PolicyCheck) -> dict[str, bool]:
    if request.permission not in {
        "admin.manage", "device.enroll", "security.configure",
        "security.read", "audit.read", "screen.request",
    }:
        raise HTTPException(status_code=400, detail="Unknown permission")
    return {"allowed": allowed(request.role, request.permission)}


@app.post("/v1/screen-sessions", tags=["screen"])
def create_screen_session() -> None:
    raise HTTPException(
        status_code=501,
        detail="Screen sessions are disabled until device-side OS consent, device attestation, encrypted signaling, and audit enforcement are integrated.",
    )


@app.post("/v1/scans", tags=["scanning"])
def submit_scan() -> None:
    raise HTTPException(
        status_code=501,
        detail="Scan ingestion is disabled until authenticated device enrollment and signed scan-result validation are implemented.",
    )
