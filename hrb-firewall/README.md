# HRB Firewall — development project

**Current stage:** authenticated backend foundation. Not yet a production firewall, antivirus, or installable mobile app.

## Fixed product decisions
- Deep Scan; Multi Admin; Android + iOS + HRB Private Server.
- Roles: Owner, Super Admin, Security Admin, Viewer, Device User.
- Admin login uses scrypt password hashes, short-lived signed access tokens, server-side session records, logout revocation, and temporary lockout after repeated failed attempts.
- Owner bootstrap is a local CLI operation only; there is no public first-admin registration endpoint. Owner can create Super Admin, Security Admin, and Viewer accounts; account deactivation revokes active sessions. TOTP MFA can be enabled per admin; secrets are encrypted at rest. Owner can create Super Admin, Security Admin, and Viewer accounts; account deactivation revokes active sessions.
- Screen sharing is opt-in and must be started by the device user through Android MediaProjection or iOS ReplayKit. Admin role alone never grants capture permission.
- Android VPNService and iOS Network Extension are platform-specific; iOS entitlements require Apple's approval.
- iOS apps cannot generally scan other apps' private files. No universal device-wide scan claim.

## Backend capabilities implemented
- FastAPI health endpoint.
- One-time, expiring device-enrollment invitations; device credentials are returned once and only SHA-256 digests are stored. Devices can heartbeat, upload Deep Scan summaries, and be revoked by admins.
- Admin login, current-admin identity, logout/session revocation.
- Owner and Super Admin admin-list access; only Owner can create or deactivate admin accounts. Viewer is read-only.
- Admin audit-event listing with bounded pagination.
- Security Admin and above may request future screen sessions, but session creation remains disabled pending device consent/attestation and encrypted signaling.
- PostgreSQL schema baseline and SQLAlchemy models for admins, sessions, devices, enrollment invitations, audit events, and scan results.
- Automated tests and GitHub Actions.

## Local development
Python 3.11+:
```sh
cd hrb-firewall/server
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pytest -q
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Copy `.env.example` to `.env` inside `hrb-firewall/server`. Set independent random `HRB_JWT_SECRET` and `HRB_ENCRYPTION_KEY` values, each at least 32 bytes. For Docker Compose, copy the repository-root `.env.example` to `.env` and set a long random `POSTGRES_PASSWORD`.

Create the first Owner from a trusted local shell:
```sh
HRB_ALLOW_OWNER_BOOTSTRAP=1 python -m app.bootstrap_owner
```
The operation refuses to run unless explicitly enabled and refuses if any admin already exists. Disable the flag after bootstrap. Never expose this command through a web route.

Docker Compose binds the API to localhost and does not publish PostgreSQL or Redis ports.

## Planned milestones
1. Complete persistent identity, MFA enrollment/recovery, stronger audit integrity, and production rate limiting.
2. Device enrollment with one-time hashed credentials and device attestation.
3. Android Deep Scan engine and VPNService integration.
4. Android MediaProjection consent flow and encrypted WebRTC signaling.
5. Dashboard with RBAC and audit review.
6. iOS ReplayKit and eligible Network Extension integration.
7. Threat intelligence updates, signed scan definitions, and security testing.

No screen recording is stored by this service. A future live stream must be end-to-end encrypted, visible to the device user, revocable, time-limited, and audited.
