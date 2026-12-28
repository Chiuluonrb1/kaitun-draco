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
11. Default to one scan. Continuous polling requires an explicit `--watch` flag.
12. Pin candidate downloads to the exact source commit SHA and record the inbox manifest blob SHA so manifest-only changes are reprocessed.
13. Treat any failed or blocked proposal, including an invalid inbox folder, as a failed overall health scan.
14. Rotate local logs to bounded size and validate remote file type, declared length, Base64 encoding, and decoded length before using content.

## Offline regression tests

Run the built-in tests without network access or candidate execution:

`python -m unittest discover -s bridge/termux -p 'test_*.py' -v` (from the repository checkout root)

The repository CI workflow also compiles the House 3 Python sources and runs these regression tests when GitHub Actions is enabled for the bridge branch.

## Local safety

- Token location: `config/github_token`, permission mode `600`.
- State, logs, reports, and staging remain under `~/kaitun-draco-bridge/`.
- Never print or upload the token.
- Never upload local logs, environment variables, or private account data.
- Never write to `main`, the live script, or any path outside the staging directory.

A `passed` result means only that the declared files passed the available static checks. It is not a runtime test and does not authorize promotion.
