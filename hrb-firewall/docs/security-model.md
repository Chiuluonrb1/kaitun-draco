# HRB Firewall security model

## Admin roles
- Owner: only role allowed to manage admin identities and role assignments.
- Super Admin: device enrollment and broad operational administration; cannot supersede Owner.
- Security Admin: security configuration, security events, and screen-session requests.
- Viewer: read-only access to permitted status and audit data.
- Device User: controls local device permissions and screen-capture consent; not an administrative dashboard role.

## Screen sharing
1. An authorized admin may request a session.
2. The enrolled device must show a clear local prompt and obtain the platform OS capture grant.
3. The device reports a short-lived, device-bound consent reference.
4. The server validates current consent, admin authorization, device status, expiry, and audit requirements before signaling.
5. User stop, OS revocation, timeout, or device disconnect ends the session.
6. Stream media is end-to-end encrypted and is not stored by default.

A server-side boolean supplied by a dashboard is not proof of OS consent. Production must add platform-specific attestation and replay protection before enabling session creation.

## Data minimization
Collect only device identifiers, platform/app version, security events, scan summaries, and necessary audit metadata. Do not collect personal files or screen media unless the user explicitly starts the relevant feature. Avoid HTTPS interception and do not claim whole-device inspection.

## Production gates
No public deployment until authentication, MFA, token revocation, secure secret storage, TLS, rate limiting, audit integrity, dependency scanning, backup/restore, penetration testing, and incident response are implemented and reviewed.
