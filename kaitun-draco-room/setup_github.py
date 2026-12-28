#!/usr/bin/env python3
"""Securely install a fine-grained GitHub token for the fixed Kaitun repo."""
import getpass
import os
import stat
import urllib.error
import urllib.request
from pathlib import Path

TOKEN_FILE = Path.home() / ".config" / "kaitun-draco-bridge" / "github_token"
if not TOKEN_FILE.exists():
    TOKEN_FILE = Path.home() / "kaitun-draco-bridge" / "config" / "github_token"
REPO = "Chiuluonrb1/kaitun-draco"

def main():
    print("CAU HINH GITHUB CHO KAITUN DRACO")
    print("Tao Fine-grained personal access token tren GitHub.")
    print("Chi chon repository Chiuluonrb1/kaitun-draco.")
    print("Quyen can co: Contents = Read and write; Metadata = Read-only.")
    print("Khong can quyen Actions, Administration, Workflows hoac account.")
    if TOKEN_FILE.is_symlink():
        print("Tu choi token file la symbolic link.")
        return 1
    if TOKEN_FILE.is_file():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        print("Dang kiem tra token GitHub da luu trong Termux.")
    else:
        token = getpass.getpass("Dan token (ky tu se duoc an): ").strip()
    if not token or len(token) > 4096:
        print("Token rong hoac khong hop le.")
        return 1

    request = urllib.request.Request(
        "https://api.github.com/repos/" + REPO,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Kaitun-Draco-Room-Setup",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            import json
            data = json.loads(response.read(500000).decode("utf-8"))
        if data.get("full_name", "").lower() != REPO.lower():
            print("Token khong truy cap dung repository.")
            return 1
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        print("Khong xac minh duoc token/repository. Khong luu token.")
        return 1

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if TOKEN_FILE.parent.is_symlink():
        print("Tu choi thu muc cau hinh khong an toan.")
        return 1
    os.chmod(TOKEN_FILE.parent, 0o700)
    fd = os.open(str(TOKEN_FILE), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(token + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(TOKEN_FILE, 0o600)
    print("Da xac minh va luu token trong bo nho rieng cua Termux.")
    print("Khong hien thi token; khong dong bo len GitHub.")
    print("Luu y: token chi duoc gioi han theo repository; can bao ve nhanh main bang Ruleset.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
