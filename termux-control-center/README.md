# HRB Control Center (Termux)

A lightweight, on-demand menu for Android Termux.

## Design goals

- Python standard library only; no pip installation required.
- No daemon, background loop, auto-start, or always-on monitor.
- Does not load Qwen3 or start llama-server.
- Does not read .env files, API keys, GitHub tokens, or chat contents.
- Git inspection is read-only: no fetch, pull, push, commit, or checkout.
- File listing is read-only: no delete, move, rename, or overwrite.
- AI Room is launched only after the user explicitly selects menu item 3.

## Menu

1. Phone overview: RAM, Swap, storage, and optional battery status.
2. Project and local-AI file checks (existence and file sizes only).
3. Launch the existing ~/kaitun-draco-room/room.py.
4. Read-only Git status for known local project directories.
5. List the top level of Termux HOME.
6. Check available Termux commands.
0. Exit.

## Install on Termux

Run this from Termux:

    curl -fsSL https://raw.githubusercontent.com/Chiuluonrb1/kaitun-draco/feature/hrb-control-center/termux-control-center/install.sh | bash

Then launch manually:

    hrb-center

The installer downloads one Python file, syntax-checks it, and installs it as
$PREFIX/bin/hrb-center. If an earlier hrb-center exists, it creates a
timestamped backup before replacing it. It does not edit .bashrc,
.bash_profile, or the AI Room launch configuration.

## Uninstall

    rm -f "$PREFIX/bin/hrb-center"

Timestamped .bak.* files are left untouched and can be restored manually.

## Compatibility

Designed for Termux with Python 3.9+ and a standard Android /proc/meminfo.
Missing optional tools (termux-battery-status or git) are reported without
installing packages automatically.
