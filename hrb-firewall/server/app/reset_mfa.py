"""Emergency MFA reset from a trusted local server shell."""
import os
import sys
from datetime import datetime, timezone
from sqlalchemy import select
from app.database import Admin, AdminSession, AuditEvent, SessionLocal, init_db


def main() -> int:
    if os.environ.get("HRB_ALLOW_MFA_RESET") != "1":
        print("Set HRB_ALLOW_MFA_RESET=1 for this local-only operation.", file=sys.stderr)
        return 2
    init_db()
    db = SessionLocal()
    try:
        email = input("Admin email to reset MFA: ").strip().lower()
        admin = db.scalar(select(Admin).where(Admin.email == email))
        if admin is None:
            print("Admin not found.", file=sys.stderr)
            return 3
        if input("Type RESET MFA to confirm: ").strip() != "RESET MFA":
            print("Cancelled.")
            return 4
        admin.mfa_enabled = False
        admin.mfa_secret = None
        admin.mfa_pending_secret = None
        now = datetime.now(timezone.utc)
        sessions = db.scalars(select(AdminSession).where(AdminSession.admin_id == admin.id, AdminSession.revoked_at.is_(None))).all()
        for session in sessions:
            session.revoked_at = now
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.mfa_reset_local", outcome="success", details={"method": "trusted_local_cli"}))
        db.commit()
        print("MFA reset. All active sessions were revoked. Sign in and enroll MFA again.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
