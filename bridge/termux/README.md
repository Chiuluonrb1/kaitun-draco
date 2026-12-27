# Termux endpoint

The versioned connector source is `bridge/termux/bridge.py` on this bridge branch. The installed Termux copy is `~/kaitun-draco-bridge/bridge.py`.

## Responsibilities

1. Read the narrowly scoped GitHub token from the local config file only.
2. Read the bridge branch and discover proposal manifests under `bridge/inbox/`.
3. Validate protocol identity, proposal ID, source branch, target paths, timestamps, and file-size limits.
4. Download only the two allowlisted Lua files from the exact proposal branch into a unique staging directory.
5. Never execute downloaded code.
6. Run a static Luau syntax check only when `luau-compile` is installed. If unavailable, report `blocked`; do not substitute a standard Lua parser for Luau.
7. Publish sanitized reports to `bridge/outbox/` and verify each upload by reading it back.
8. Track processed proposal IDs locally to avoid repeated processing.
9. Publish a local health report after every scan; upload a verified GitHub heartbeat at most every five minutes during healthy operation, and upload failures immediately.
10. Include the Git blob SHA of the running `bridge.py` in each health report so the installed runner can be matched exactly to the versioned source.
10. Default to one scan. Continuous polling requires an explicit `--watch` flag.

## Local safety

- Token location: `config/github_token`, permission mode `600`.
- State, logs, reports, and staging remain under `~/kaitun-draco-bridge/`.
- Never print or upload the token.
- Never upload local logs, environment variables, or private account data.
- Never write to `main`, the live script, or any path outside the staging directory.

A `passed` result means only that the declared files passed the available static checks. It is not a runtime test and does not authorize promotion.
