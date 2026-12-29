# HRB Firewall dashboard

React + TypeScript dashboard source.

## Implemented
- Admin login, optional TOTP code, MFA setup/confirmation/disable, and current identity display.
- Device inventory, device revocation, and one-time enrollment-token creation.
- Owner-only creation of Super Admin, Security Admin, and Viewer accounts, plus audited MFA reset for another admin.
- Audit-event view.
- Bearer token held only in page memory; no localStorage/sessionStorage persistence.

## Not implemented
- Live screen viewer/WebRTC. Screen sessions remain unavailable until user-consented capture transport is built and reviewed.
- MFA setup/recovery UI.
- HTTPS deployment/reverse proxy and production origin configuration.

## Local development
```sh
npm install
npm run dev
```
Set `VITE_HRB_API_URL` to the API origin if it is not `http://127.0.0.1:8000`. Configure `HRB_CORS_ORIGINS` on the server to include the exact dashboard origin. Production origins must use HTTPS.

For a production build, copy `.env.example` to `.env` and set `VITE_HRB_API_URL` to the HTTPS API origin before running `npm run build`. GitHub Actions uploads the compiled `dist/` directory as `hrb-firewall-dashboard-dist` for 14 days; it is a static frontend bundle, not a hosted service.


## DNS Firewall rules panel

The dashboard reads and manages the server-side DNS domain rules through the authenticated `/v1/firewall/rules` API. Owner, Super Admin, and Security Admin can create, enable/disable, and delete rules; Viewer can read them. Devices fetch the active list from `/v1/device/firewall/rules` when Android DNS Firewall starts. This is a DNS domain list, not a universal packet firewall: DNS-over-HTTPS/TLS and direct-IP traffic may bypass it, and rule changes are not pushed live to already-running devices.

For deployment, set `VITE_HRB_API_URL` to the exact HTTPS API origin before building. The localhost default is for development only.
