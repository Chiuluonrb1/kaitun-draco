"""Create the first Owner from a trusted local shell; no network bootstrap route exists."""
import getpass
import os
import sys

from sqlalchemy import select

from app.database import Admin, SessionLocal, init_db
from app.security import hash_password


def main() -> int:
    if os.environ.get("HRB_ALLOW_OWNER_BOOTSTRAP") != "1":
        print("Set HRB_ALLOW_OWNER_BOOTSTRAP=1 for this one-time local operation.", file=sys.stderr)
        return 2
    init_db()
    db = SessionLocal()
    try:
        if db.scalar(select(Admin.id).limit(1)) is not None:
            print("Bootstrap refused: an admin already exists.", file=sys.stderr)
            return 3
        email = input("Owner email: ").strip().lower()
        if "@" not in email or len(email) > 320:
            print("Invalid email.", file=sys.stderr)
            return 4
        password = getpass.getpass("Owner password (12+ characters): ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            return 5
        try:
            encoded = hash_password(password)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 6
        db.add(Admin(email=email, password_hash=encoded, role="owner"))
        db.commit()
        print("Owner created. Disable HRB_ALLOW_OWNER_BOOTSTRAP and remove bootstrap access.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
