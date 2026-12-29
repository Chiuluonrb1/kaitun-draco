"""Emergency admin password reset from a trusted local server shell."""
import getpass
import os
import sys
from datetime import datetime, timezone
from sqlalchemy import select
from app.database import Admin, AdminSession, AuditEvent, SessionLocal, init_db
from app.security import hash_password


def main() -> int:
    if os.environ.get("HRB_ALLOW_PASSWORD_RESET") != "1":
        print("Set HRB_ALLOW_PASSWORD_RESET=1 for this local-only operation.", file=sys.stderr)
        return 2
    init_db()
    db = SessionLocal()
    try:
        email = input("Admin email: ").strip().lower()
        admin = db.scalar(select(Admin).where(Admin.email == email))
        if admin is None:
            print("Admin not found.", file=sys.stderr)
            return 3
        if input("Type RESET PASSWORD to confirm: ").strip() != "RESET PASSWORD":
            print("Cancelled.")
            return 4
        password = getpass.getpass("New password (12+ characters): ")
        confirm = getpass.getpass("Confirm new password: ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            return 5
        try:
            admin.password_hash = hash_password(password)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 6
        now = datetime.now(timezone.utc)
        sessions = db.scalars(select(AdminSession).where(AdminSession.admin_id == admin.id, AdminSession.revoked_at.is_(None))).all()
        for session in sessions:
            session.revoked_at = now
        db.add(AuditEvent(actor_admin_id=admin.id, event_type="admin.password_reset_local", outcome="success", details={"method": "trusted_local_cli"}))
        db.commit()
        print("Password reset. All active sessions were revoked.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
