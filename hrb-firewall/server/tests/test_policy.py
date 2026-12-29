from app.policy import Role, allowed


def test_owner_only_admin_management():
    assert allowed(Role.OWNER, "admin.manage")
    assert not allowed(Role.SUPER_ADMIN, "admin.manage")
    assert not allowed(Role.VIEWER, "admin.manage")


def test_security_admin_can_read_and_request_screen_only():
    assert allowed(Role.SECURITY_ADMIN, "security.read")
    assert allowed(Role.SECURITY_ADMIN, "screen.request")
    assert not allowed(Role.SECURITY_ADMIN, "device.enroll")


def test_viewer_is_read_only():
    assert allowed(Role.VIEWER, "security.read")
    assert allowed(Role.VIEWER, "audit.read")
    assert not allowed(Role.VIEWER, "security.configure")
    assert not allowed(Role.VIEWER, "screen.request")


def test_unknown_role_or_permission_denied():
    assert not allowed("root", "admin.manage")
    assert not allowed(Role.OWNER, "unknown.permission")
