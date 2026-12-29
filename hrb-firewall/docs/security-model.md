# HRB Firewall security model

## Admin roles
- Owner: only role allowed to manage admin identities and role assignments.
- Super Admin: device enrollment and broad operational administration; cannot supersede Owner.
- Security Admin: security configuration, security events, and screen-session requests.
- Viewer: read-only access to permitted status and audit data.
- Device User: controls local device permissions and screen-capture consent; not an administrative dashboard role.

## Admin authentication
- Passwords use scrypt hashes; access tokens are short-lived and backed by revocable server-side sessions.
- Repeated failed login attempts trigger a temporary lockout.
- TOTP MFA secrets are encrypted at rest using a separate deployment encryption key.
- Owner may reset another admin's MFA; this revokes that admin's active sessions and writes an audit event.
- Production must use independent high-entropy JWT and encryption keys stored outside the repository. Key rotation requires an explicit migration plan.

## Android DNS filtering
- The current VPNService routes only DNS queries to a synthetic resolver through TUN; ordinary IP traffic is not captured or forwarded by HRB.
- User-entered domain rules are checked locally. Allowed DNS queries are forwarded to the configured upstream resolver.
- DNS-over-HTTPS/TLS, some IPv6 paths, and hard-coded resolver apps may bypass this limited feature. It is not a complete network firewall and does not inspect HTTPS payloads.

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
