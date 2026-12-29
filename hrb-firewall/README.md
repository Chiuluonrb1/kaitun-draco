# HRB Firewall — development project

**Current stage:** backend authentication/device management, Android Deep Scan + DNS-only filter, iOS enrollment/file-hash foundation, and React dashboard. This is not yet a production antivirus, full network firewall, or live remote-screen product.

## Fixed product decisions
- Deep Scan; Multi Admin; Android + iOS + HRB Private Server.
- Roles: Owner, Super Admin, Security Admin, Viewer, Device User.
- Admin passwords use scrypt; access tokens are short-lived and backed by revocable sessions. Failed login attempts are temporarily locked out.
- Optional TOTP MFA is encrypted at rest with a separate deployment key. Owner can reset another admin's MFA; that revokes the target's sessions.
- Owner bootstrap is local CLI only. Owner creates Super Admin, Security Admin, and Viewer accounts; there is no public first-admin registration.
- Device enrollment uses short-lived one-time invitations. Device credentials are returned once and only SHA-256 digests are stored server-side.
- Screen sharing requires explicit user initiation and Android MediaProjection / iOS ReplayKit OS consent. Admin role alone never grants capture permission.

## Implemented

### Private server
- FastAPI health, admin login/logout, server-enforced RBAC, TOTP MFA setup/confirm/disable, session revocation, admin lifecycle, and audit event listing.
- One-time device enrollment, device credentials, heartbeat, revocation, authenticated Deep Scan result ingestion, and scan history.
- PostgreSQL schema, SQLAlchemy models, Docker Compose with localhost-only API port and private database network.
- Screen-session control plane is implemented at the API layer: short-lived device consent records, admin requests, device request listing/accept/reject/revoke, and single-use signaling tickets. Android now registers a 10-minute consent after MediaProjection approval and exposes an explicit on-device accept/reject flow. Owner can view any active session; Super Admin/Security Admin can obtain a viewer ticket only for a session they requested. iOS does not yet connect ReplayKit consent to this API, and WebRTC media clients are not connected.

### Android
- Kotlin app source and CI build.
- Installed-app inventory and user-selected APK scanning, SHA-256 for readable APKs, signing-certificate digest, and static permission heuristics. Selected APKs are deleted from temporary cache after scan. Results may be partial where Android blocks APK access.
- HTTPS device enrollment; credential encrypted with Android Keystore; heartbeat and opt-in Deep Scan result upload (disabled by default).
- A limited DNS-only VpnService: user-entered and admin-managed domains are blocked; only DNS requests to the synthetic resolver traverse the TUN interface. Other IP traffic is not routed through HRB.
- MediaProjection consent/foreground-service test path. It discards frames locally; no video is sent or stored.

### iOS
- SwiftUI app source and XcodeGen project specification.
- HTTPS device enrollment with credential stored in Keychain.
- User-selected file hashing with CryptoKit; upload of hashes is opt-in.
- ReplayKit broadcast picker and extension entry point. The extension currently discards frames; no remote video is sent or stored.

### Dashboard
- React + TypeScript admin console: login, MFA controls, device list/revocation, one-time enrollment tokens, admin creation/MFA reset, DNS domain-rule management, scan history, and audit view.
- Bearer token is kept in page memory, not localStorage.

## Platform limits that remain
- Android DNS-only filtering does not cover DoH/DoT, all IPv6 paths, or apps using hard-coded resolvers. It does not decrypt HTTPS or inspect all network traffic.
- Android static heuristics are not a definitive malware verdict. Signed threat definitions, reputation lookup, behavior monitoring, and quarantine are not yet integrated.
- iOS cannot generally scan other apps' private files. Network Extension requires Apple's entitlement.
- Live remote screen viewing is not end-to-end implemented. The server has consent-gated session state and WebSocket signaling, but Android/iOS do not yet publish WebRTC video and the dashboard has no media viewer.

## Local development

Backend (Python 3.11+):
```sh
cd hrb-firewall/server
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
pytest -q
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Set independent secrets before starting the private server. Generate them locally (never paste them into chat or commit them):
```sh
# JWT signing secret (hex string, 32 random bytes)
openssl rand -hex 32
# Separate MFA encryption secret (32 random bytes)
openssl rand -hex 32
# PostgreSQL password (32 random bytes)
openssl rand -hex 32
```
Put the JWT and MFA encryption keys in `hrb-firewall/server/.env`; put the PostgreSQL password and `HRB_ENV=production` in the repository-root `.env`. Set `HRB_CORS_ORIGINS` in the server `.env` to the exact HTTPS dashboard origin. Production startup rejects placeholder keys, reused JWT/encryption keys, and short database passwords. Never commit real secrets.

Create the first Owner from a trusted local shell:
```sh
HRB_ALLOW_OWNER_BOOTSTRAP=1 python -m app.bootstrap_owner
```
Disable the flag after bootstrap. Never expose bootstrap through a web route.

Emergency local-only recovery (requires shell access to the private server):
```sh
HRB_ALLOW_MFA_RESET=1 python -m app.reset_mfa
HRB_ALLOW_PASSWORD_RESET=1 python -m app.reset_admin_password
```
Both commands require typed confirmation and revoke all active sessions for the target admin. Never expose them through HTTP or leave their environment flags enabled.

Android: open `hrb-firewall/android` in Android Studio with JDK 17 and SDK Platform 35.

iOS: on macOS, install XcodeGen, then run `xcodegen generate` inside `hrb-firewall/ios`.

Dashboard:
```sh
cd hrb-firewall/dashboard
npm install
npm run dev
```
Configure `HRB_CORS_ORIGINS` on the server to the exact dashboard origin. Production origins must use HTTPS.

## Remaining milestones
1. Security hardening: MFA recovery, audit integrity, rate limiting, deployment secrets, backups, penetration testing.
2. Android signed threat-definition feed, improved APK scanning, and broader network-filter coverage.
3. User-consented encrypted WebRTC live screen sessions and dashboard viewer.
4. iOS physical-device validation and eligible Network Extension integration.
5. Production deployment, monitoring, incident response, and app signing.

No screen recording is stored by the current service. Future live streams must be end-to-end encrypted, visible to the device user, revocable, time-limited, and audited.
