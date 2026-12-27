# Proposal format — House 2 to House 3

## 1. Create a proposal ID

Use 1–64 ASCII letters, digits, dots, underscores, or hyphens. It must start with a letter or digit. Example: `draco-fix-001`.

## 2. Create the payload branch

Create `bridge/proposals/<proposal_id>` from the current `main` revision. Commit only the candidate file or files at their exact allowlisted paths:
- `chiuluonrb.kaitun-draco.lua`
- `hrb_payload.bin.lua`

Do not commit tokens, credentials, private user data, logs, or unrelated files.

## 3. Add the manifest on the bridge branch

Create `bridge/inbox/<proposal_id>/proposal.json` on `bridge/house2-bootstrap`.

Example:

```json
{
  "protocol": "kaitun-draco-bridge",
  "version": 1,
  "proposal_id": "draco-fix-001",
  "created_at_utc": "2026-12-27T00:00:00Z",
  "source_branch": "bridge/proposals/draco-fix-001",
  "target_files": [
    "chiuluonrb.kaitun-draco.lua"
  ],
  "change_summary": "Describe the proposed change without secrets."
}
```

The branch name must exactly equal `bridge/proposals/<proposal_id>`. The manifest path must exactly match its proposal ID directory.

## 4. How House 3 processes it

House 3 discovers the manifest, validates it, fetches only the listed allowlisted files from the declared branch, stores them in a unique staging directory, and runs static Luau compilation if `luau-compile` is available.

If the compiler is missing, the report is `blocked`. Downloaded source is never executed.

## 5. Reports and promotion

A sanitized report is written to `bridge/outbox/<proposal_id>.json` and verified by reading it back. A passed report is not runtime validation. No proposal is merged or copied into the live script automatically. Promotion requires explicit user approval and a separate review.
