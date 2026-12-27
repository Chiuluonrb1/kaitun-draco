# Kaitun Draco — House 2 Bridge

This directory defines the GitHub-side exchange point between ChatGPT and the Termux runner.

## Safety boundary

- The bridge contract and inbox/outbox live on `bridge/house2-bootstrap`.
- Candidate code lives on a dedicated `bridge/proposals/<proposal_id>` branch.
- The default `main` branch and live Kaitun Draco script are never modified by the connector.
- This repository is public. Never commit tokens, API keys, passwords, private account data, or `.env` files.
- Termux validates and tests candidates only in isolated staging directories.
- Candidate code is never executed automatically.
- Promotion to `main` or a live script requires a separate, explicit user-approved process.

## Exchange layout

- `protocol-v1.json`: machine-readable contract.
- `PROPOSAL_FORMAT.md`: complete proposal authoring instructions.
- `inbox/<proposal_id>/proposal.json`: proposal manifest.
- `outbox/`: sanitized Termux reports.
- `termux/README.md`: Termux connector behavior and safety rules.
- `termux/bridge.py`: versioned House 3 runner source, including local health reports and a five-minute healthy heartbeat (errors report immediately).
- `termux/update_manager.py`: approval-gated runner updater with staging, backup, path checks, and rollback on verification failure.

## Intended flow

1. ChatGPT creates a dedicated candidate branch named `bridge/proposals/<proposal_id>`.
2. ChatGPT commits only allowlisted candidate files to that branch.
3. ChatGPT writes the proposal manifest under `bridge/inbox/<proposal_id>/proposal.json` on the bridge branch.
4. Termux discovers new manifests, validates all fields and paths, and downloads candidate files into staging.
5. Termux performs static checks only and publishes a sanitized report to `bridge/outbox/`.
6. ChatGPT reads the report and revises the proposal if necessary.
7. Promotion remains separate and requires explicit user approval.

The connector's default mode is one scan. Continuous polling requires an explicit watch flag.
