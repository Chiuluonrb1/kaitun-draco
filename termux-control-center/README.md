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
7. HRB Firewall project manager: status, safe workspace initialization, platform plan, folder opening, and safe source sync from the project branch.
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

## HRB Firewall manager

Select menu item 7 in `hrb-center`.

- Configuration: Deep Scan and Multi Admin.
- Platforms: Android, iOS, and HRB Private Server.
- The submenu can inspect the workspace, initialize `~/hrb-firewall` without
  overwriting existing files, display the implementation constraints, and
  request opening the workspace folder, and download/update HRB Firewall source files from the feature branch. The sync extracts only the hrb-firewall subtree and preserves local .env files, databases, and virtual environments.
- It does not install or claim to deliver a finished APK, iOS app, firewall,
  antivirus engine, or production server. Those components require separate
  implementation, platform permissions/entitlements, and security testing.
- Screen sharing must be explicitly started and authorized by the device user.


## Updating and syncing HRB Firewall on Termux

Run this once in Termux to install the latest Control Center menu:
```sh
curl -fsSL https://raw.githubusercontent.com/Chiuluonrb1/kaitun-draco/feature/hrb-control-center/termux-control-center/install.sh | bash
```
Then open `hrb-center`, choose `7` (HRB Firewall), then `5` (download/update source). The sync creates `~/hrb-firewall`, extracts only the HRB Firewall subtree from this branch, and preserves local `.env`, database, and virtual-environment files. It does not start background services.
