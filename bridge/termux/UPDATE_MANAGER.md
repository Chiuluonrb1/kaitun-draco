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

Before applying, stop any foreground `bridge.py --watch` process with Ctrl+C. The updater replaces the on-disk file but does not hot-reload or terminate an already-running Python process.

After reviewing and explicitly approving that exact update, apply it:

`python ~/kaitun-draco-bridge/update_manager.py --apply <id>`

The updater validates the fixed target, manifest, and SHA-256; rejects unsafe symlink/non-directory paths; stages and syntax-checks a copy; creates a uniquely named backup; and replaces the installed runner atomically. It restores the previous runner if the installed syntax check or update-report read-back fails. Temporary and rollback paths are unique to avoid collisions.

Applying is never automatic. A successful syntax check is not runtime validation. Restart the runner after applying. Backups remain local under `backups/bridge-updates/`.

## Safety boundaries

- No automatic update or overwrite.
- Only `bridge.py` can be changed by this updater.
- No Lua game script is in scope.
- Candidate code is syntax-checked, not executed during review.
- Token, local logs, and environment data are never uploaded.
- Updates and reports stay on `bridge/house2-bootstrap`, not `main`.
