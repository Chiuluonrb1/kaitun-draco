# Bridge inbox

This folder contains proposal manifests from ChatGPT for the Termux runner.

## Layout

Each proposal has a directory:

`bridge/inbox/<proposal_id>/proposal.json`

The manifest identifies a dedicated payload branch:

`bridge/proposals/<proposal_id>`

The payload branch contains the candidate files at their exact repository paths, for example:
- `chiuluonrb.kaitun-draco.lua`
- `hrb_payload.bin.lua`

## Manifest requirements

Every manifest must follow `../protocol-v1.json` and include:
- `protocol`: `kaitun-draco-bridge`
- `version`: `1`
- `proposal_id`: 1–64 safe ASCII letters, digits, dots, underscores, or hyphens
- `created_at_utc`: ISO-8601 UTC timestamp
- `source_branch`: exactly `bridge/proposals/<proposal_id>`
- `target_files`: non-empty list containing only the two allowlisted Lua paths
- `change_summary`: short description, with no secrets or private data

The manifest is metadata only. Candidate source files are read from the dedicated source branch, never from `main`.

## Safety rules

- Never include credentials, tokens, passwords, private account data, or environment dumps.
- Never target paths outside the allowlist.
- Termux downloads candidates into a unique staging directory.
- Candidate code is never executed. Static syntax checking uses `luau-compile`; if it is unavailable, the result must be `blocked`.
- A successful static check is not runtime validation and does not authorize promotion.
- No proposal automatically modifies `main` or the live script.
