# HRB Firewall security model

## Admin roles
- Owner: only role allowed to manage admin identities and role assignments; may receive viewer tickets for any active, consented session.
- Super Admin: device enrollment and broad operational administration; cannot supersede Owner.
- Security Admin: security configuration, security events, and screen-session requests; may view only sessions that the same admin requested.
- Viewer: read-only access to permitted status and audit data.
- Device User: controls local device permissions and must accept each screen-session request on the device.

## Admin authentication
- Passwords use scrypt hashes; access tokens are short-lived and backed by revocable server-side sessions.
- Repeated failed login attempts trigger a temporary lockout.
- TOTP MFA secrets are encrypted at rest using a separate deployment encryption key.
- Owner may reset another admin's MFA; this revokes that admin's active sessions and writes an audit event.
- Production must use independent high-entropy JWT and encryption keys stored outside the repository. Key rotation requires an explicit migration plan.

## Android DNS filtering
- The current VPNService routes only DNS queries to a synthetic resolver through TUN; ordinary IP traffic is not captured or forwarded by HRB.
- User-entered and admin-managed domain rules are checked locally. Enrolled Android devices fetch enabled rules over authenticated HTTPS when the DNS filter starts. Allowed DNS queries are forwarded to the configured upstream resolver.
- DNS-over-HTTPS/TLS, some IPv6 paths, and hard-coded resolver apps may bypass this limited feature. It is not a complete network firewall and does not inspect HTTPS payloads.

## Screen-session control
1. The device user starts capture through the operating system's MediaProjection (Android) or ReplayKit (iOS) UI.
2. The device client registers a short-lived consent reference only after that OS grant. The user must separately accept each requested session on-device.
3. An authorized admin may request a session. The server checks device status and current consent before creating a pending request.
4. Device acceptance activates the session. Device and authorized admin receive short-lived, single-use signaling tickets. Owner may view any active session; a Super Admin or Security Admin may view only a session they personally requested.
5. WebSocket signaling relays SDP/ICE messages only. The relay registry is in-memory and therefore requires one server process; horizontal scaling needs a reviewed shared relay such as Redis Pub/Sub. The current repository does not yet include a connected WebRTC media client, so this control plane does not itself provide a live video stream.
6. Device stop, OS revocation, consent expiry, or disconnect ends the session. Stream media must be end-to-end encrypted and must not be stored by default.

The API exposes a device-only pending-request list so an enrolled device can display requests before the user accepts. The Android client connects its MediaProjection approval, 10-minute consent registration, pending-request list, and explicit accept/reject UI to this API. The iOS ReplayKit client does not yet connect its consent callback or request-approval UI. The server cannot independently attest that an OS permission dialog was displayed. Production must add platform-specific attestation/replay protection and test revocation behavior before enabling live media.

## Data minimization
Collect only device identifiers, platform/app version, security events, scan summaries, and necessary audit metadata. Do not collect personal files or screen media unless the user explicitly starts the relevant feature. Avoid HTTPS interception and do not claim whole-device inspection.

## Production gates
No public deployment until authentication, MFA recovery, token revocation, secure secret storage, TLS, rate limiting, audit integrity, dependency scanning, backup/restore, penetration testing, and incident response are implemented and reviewed.
