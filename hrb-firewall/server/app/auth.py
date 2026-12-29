from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Admin, SessionLocal
from app.security import verify_access_token
from app.policy import Role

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
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid access token subject")
    admin = db.get(Admin, admin_id)
    if admin is None or not admin.active or admin.role != claims.get("role"):
        raise HTTPException(status_code=401, detail="Admin account is inactive or changed")
    return admin


def require_roles(*roles: Role):
    def dependency(admin: Admin = Depends(current_admin)) -> Admin:
        if Role(admin.role) not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permission")
        return admin
    return dependency
