#!/usr/bin/env python3
"""Securely install or replace a fine-grained GitHub token for the fixed repo."""
import argparse
import getpass
import json
import os
import stat
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_FILE = Path.home() / ".config" / "kaitun-draco-bridge" / "github_token"
if not TOKEN_FILE.exists():
    TOKEN_FILE = Path.home() / "kaitun-draco-bridge" / "config" / "github_token"
REPO = "Chiuluonrb1/kaitun-draco"
BRANCH = "bridge/kaitun-draco-room"


def validate_token(token: str) -> str:
    """Validate token shape and read access to the exact repository and branch."""
    if not isinstance(token, str):
        raise ValueError("Token khong hop le.")
    token = token.strip()
    if not token or len(token) > 4096 or not token.startswith("github_pat_"):
        raise ValueError("Can Fine-grained PAT co tien to github_pat_.")
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kaitun-Draco-Room-Setup",
    }
    urls = (
        "https://api.github.com/repos/" + REPO,
        "https://api.github.com/repos/" + REPO + "/branches/"
        + urllib.parse.quote(BRANCH, safe="/"),
    )
    for url in urls:
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.loads(response.read(500000).decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise RuntimeError("Khong xac minh duoc token/repository/branch.") from exc
        if url.endswith("/" + REPO):
            if data.get("full_name", "").lower() != REPO.lower():
                raise RuntimeError("Token khong truy cap dung repository.")
        else:
            sha = data.get("commit", {}).get("sha")
            if not isinstance(sha, str) or len(sha) != 40:
                raise RuntimeError("Token khong doc duoc nhanh muc tieu.")
    return token


def save_token(token: str) -> None:
    """Atomically save only a token that has already passed validation."""
    if TOKEN_FILE.parent.is_symlink() or TOKEN_FILE.is_symlink():
        raise RuntimeError("Tu choi duong dan token la symbolic link.")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(TOKEN_FILE.parent, 0o700)
    fd, temp_name = tempfile.mkstemp(prefix="github-token.", suffix=".tmp", dir=str(TOKEN_FILE.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(token + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, TOKEN_FILE)
        os.chmod(TOKEN_FILE, 0o600)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def read_clipboard_token() -> str:
    """Read a copied token without displaying it in the terminal."""
    try:
        result = subprocess.run(
            ["termux-clipboard-get"], check=True, capture_output=True,
            text=True, encoding="utf-8", timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Khong doc duoc clipboard. Can cai Termux:API.") from exc
    token = result.stdout.strip()
    try:
        subprocess.run(
            ["termux-clipboard-set", ""], check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    if not token:
        raise RuntimeError("Clipboard dang trong; hay copy token truoc.")
    return token


def main():
    parser = argparse.ArgumentParser(description="Cau hinh GitHub cho Kaitun Draco AI Room.")
    parser.add_argument(
        "--replace", action="store_true",
        help="Nhap va xac minh token moi; giu token cu neu xac minh that bai.",
    )
    parser.add_argument(
        "--clipboard", action="store_true",
        help="Doc token tu clipboard Termux, khong can dan vao o nhap an.",
    )
    args = parser.parse_args()

    print("CAU HINH GITHUB CHO KAITUN DRACO")
    print("Repository: " + REPO)
    print("Branch: " + BRANCH)
    print("Fine-grained PAT can chon dung repository va Contents: Read and write.")
    print("Metadata: Read-only. Khong can Actions, Administration hoac Workflows.")

    if TOKEN_FILE.is_symlink():
        print("Tu choi token file la symbolic link.")
        return 1

    if TOKEN_FILE.is_file() and not args.replace:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        print("Dang kiem tra token GitHub da luu. Dung --replace de thay token.")
    else:
        if args.clipboard:
            try:
                token = read_clipboard_token()
            except RuntimeError as exc:
                print(str(exc))
                return 1
        else:
            token = getpass.getpass(
                "Dan token (o nhap an, khong hien ky tu): "
            ).strip()

    try:
        token = validate_token(token)
        save_token(token)
    except Exception as exc:
        print("KHONG LUU TOKEN:", str(exc))
        return 1

    print("Da xac minh va luu token an toan trong Termux.")
    print("Token khong duoc hien thi, dong bo hoac ghi len GitHub.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
