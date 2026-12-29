from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    SUPER_ADMIN = "super_admin"
    SECURITY_ADMIN = "security_admin"
    VIEWER = "viewer"
    DEVICE_USER = "device_user"


PERMISSIONS: dict[str, frozenset[Role]] = {
    "admin.manage": frozenset({Role.OWNER}),
    "device.enroll": frozenset({Role.OWNER, Role.SUPER_ADMIN}),
    "security.configure": frozenset({Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN}),
    "security.read": frozenset({Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER}),
    "audit.read": frozenset({Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN, Role.VIEWER}),
    "screen.request": frozenset({Role.OWNER, Role.SUPER_ADMIN, Role.SECURITY_ADMIN}),
}


def allowed(role: Role | str, permission: str) -> bool:
    try:
        normalized = Role(role)
    except ValueError:
        return False
    return normalized in PERMISSIONS.get(permission, frozenset())
