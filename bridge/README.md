# Kaitun Draco — House 2 Bridge

This directory defines the GitHub-side exchange point between ChatGPT and a Termux runner.

## Safety boundary

- This bridge is isolated on branch `bridge/house2-bootstrap`.
- It does not change the default `main` branch or the running Kaitun Draco script.
- Never commit API keys, access tokens, passwords, private account data, or `.env` files.
- This repository is public. Treat every file and commit here as public.
- Termux must validate and test incoming changes in a separate staging directory. It must not overwrite the live script automatically.

## Exchange layout

- `protocol-v1.json`: machine-readable message format.
- `inbox/README.md`: how proposed work is represented.
- `outbox/README.md`: how Termux test reports are represented.
- `termux/README.md`: responsibilities of the future Termux connector.

## Intended flow

1. ChatGPT writes a proposed change to a dedicated bridge branch or proposal file.
2. Termux fetches the proposal and verifies its schema, branch, and file allowlist.
3. Termux tests the proposal in staging and writes a sanitized report to the outbox.
4. ChatGPT reads the report and prepares the next revision.
5. Promotion to the live script remains a separate, user-approved action.

This is the GitHub-side contract only. The Termux connector has not been created yet.
