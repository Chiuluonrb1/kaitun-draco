# HRB Firewall — backend foundation

Status: **development scaffold**, not a production firewall or antivirus.

## Product decisions
- Deep Scan; Multi Admin; Android + iOS + HRB Private Server.
- Roles: Owner, Super Admin, Security Admin, Viewer, Device User.
- Screen sharing is opt-in and must be started by the device user through Android MediaProjection or iOS ReplayKit. Admin role alone never grants capture permission.
- Android VPNService and iOS Network Extension are platform-specific; iOS entitlements require Apple's approval.
- iOS apps cannot generally scan other apps' private files. No universal device-wide scan claim.

## Current milestone
This directory establishes a small FastAPI service, environment validation, role policy primitives, health endpoint, and automated tests. Sensitive operations remain disabled until persistent identity, token lifecycle, device attestation, rate limiting, and security review are implemented.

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
The service binds to localhost by default. Docker Compose binds the API to localhost and does not publish PostgreSQL or Redis ports.

## Configuration
Copy `.env.example` to `.env` and replace every placeholder before deployment. Never commit secrets. Production must use TLS at the reverse proxy, managed secret storage, PostgreSQL, backups, MFA, rate limiting, dependency scanning, and an independent security review.

## Planned milestones
1. Persistent identity, Owner bootstrap, MFA, session revocation.
2. Device enrollment with one-time hashed credentials and device attestation.
3. Android scan engine and VPNService integration.
4. Android MediaProjection consent flow and encrypted WebRTC signaling.
5. Dashboard with RBAC and immutable audit trail.
6. iOS ReplayKit and eligible Network Extension integration.
7. Threat intelligence updates, signed scan definitions, and security testing.

No screen recording is stored by this service. A future live stream must be end-to-end encrypted, visible to the device user, revocable, time-limited, and audited.
