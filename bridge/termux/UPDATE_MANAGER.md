# Approval-gated House 3 updater

This updater manages only the local bridge runner at `~/kaitun-draco-bridge/bridge.py`.
It does not update either live Lua game script.

## One-time installation

Download `bridge/termux/update_manager.py` from branch `bridge/house2-bootstrap` to:

`~/kaitun-draco-bridge/update_manager.py`

Keep the GitHub token only at `config/github_token` with mode 600.

## Update format

For update ID `<id>`, the bridge branch contains:

- `bridge/updates/inbox/<id>/update.json`
- `bridge/updates/<id>/bridge.py`

Manifest fields:

- `protocol`: `kaitun-draco-bridge-update`
- `version`: `1`
- `update_id`: exact ID
- `target_path`: `bridge.py`
- `candidate_path`: `bridge/updates/<id>/bridge.py`
- `sha256`: SHA-256 of candidate bytes
- `change_summary`: short description

## Review and apply

Check an update without changing the installed runner:

`python ~/kaitun-draco-bridge/update_manager.py --check --id <id>`

After reviewing and explicitly approving that exact update, apply it:

`python ~/kaitun-draco-bridge/update_manager.py --apply <id>`

The updater validates the fixed target, manifest, and SHA-256, compiles a staged copy, backs up the installed runner, replaces it atomically, checks the installed copy, and uploads/read-verifies a report. If the installed syntax check fails, it restores the previous runner.

Applying is never automatic. A successful syntax check is not runtime validation. Restart the runner after applying. Backups remain local under `backups/bridge-updates/`.

## Safety boundaries

- No automatic update or overwrite.
- Only `bridge.py` can be changed by this updater.
- No Lua game script is in scope.
- Candidate code is syntax-checked, not executed during review.
- Token, local logs, and environment data are never uploaded.
- Updates and reports stay on `bridge/house2-bootstrap`, not `main`.
