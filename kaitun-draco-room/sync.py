#!/usr/bin/env python3
"""Safe two-way GitHub sync for Kaitun Draco AI Room.

Only the seven allowlisted Python source files are synchronized.
Never sync databases, API keys, logs, exports, archives, or bytecode.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "Chiuluonrb1/kaitun-draco"
BRANCH = "bridge/kaitun-draco-room"
ROOT = Path(__file__).resolve().parent
TOKEN_FILE = Path.home() / ".config" / "kaitun-draco-bridge" / "github_token"
if not TOKEN_FILE.exists():
    TOKEN_FILE = Path.home() / "kaitun-draco-bridge" / "config" / "github_token"
STATE_FILE = ROOT / ".github-sync-state.json"
BACKUP_ROOT = ROOT / ".sync-backups"
ALLOW = (
    "budget.py",
    "budget_v2.py",
    "room.py",
    "secrets_store.py",
    "setup_keys.py",
    "storage.py",
    "ui_test.py",
    "github_bridge.py",
    "setup_github.py",
    "offline_ai.py",
    "setup_offline_termux.sh",
)
SECRET_PATTERNS = (
    re.compile(rb"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(rb"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}"),
)

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def git_blob_sha(raw: bytes) -> str:
    header = b"blob " + str(len(raw)).encode("ascii") + b"\0"
    import hashlib as _hashlib
    return _hashlib.sha1(header + raw).hexdigest()

def read_token() -> str:
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(
            "Khong doc duoc GitHub token. Kiem tra file config/github_token."
        ) from exc
    if not token:
        raise RuntimeError("GitHub token rong.")
    return token

def api(method: str, path: str, payload=None):
    token = read_token()
    url = "https://api.github.com/repos/" + REPO + "/" + path
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kaitun-Draco-Room-Safe-Sync",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError("GitHub HTTP %s: %s" % (exc.code, detail)) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Khong ket noi duoc GitHub: " + str(exc)) from exc

def remote_file(name: str):
    path = "contents/" + urllib.parse.quote("kaitun-draco-room/" + name, safe="/")
    query = urllib.parse.urlencode({"ref": BRANCH})
    data = api("GET", path + "?" + query)
    if data.get("type") != "file" or data.get("encoding") != "base64":
        raise RuntimeError("GitHub tra ve file khong hop le: " + name)
    raw = base64.b64decode(data["content"], validate=False)
    if len(raw) > 900_000:
        raise RuntimeError("File GitHub vuot gioi han: " + name)
    if git_blob_sha(raw) != data.get("sha"):
        raise RuntimeError("Git blob SHA khong khop: " + name)
    raw.decode("utf-8")
    return raw, data["sha"]

def load_state():
    if not STATE_FILE.exists():
        return {}
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        raise RuntimeError("File sync state hong; khong tu y ghi de.")

def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE_FILE)
    try:
        os.chmod(STATE_FILE, 0o600)
    except OSError:
        pass

def syntax_check(contents):
    """Validate each allowlisted file with its own language parser."""
    with tempfile.TemporaryDirectory(prefix="kdr-check-") as temp:
        for name, raw in contents.items():
            target = Path(temp) / name
            target.write_bytes(raw)
            if name.endswith(".py"):
                import py_compile
                py_compile.compile(
                    str(target), doraise=True,
                    cfile=str(target) + ".pyc"
                )
            elif name.endswith(".sh"):
                bash = shutil.which("bash")
                if not bash:
                    raise RuntimeError(
                        "Khong tim thay Bash de kiem tra cu phap: " + name
                    )
                result = subprocess.run(
                    [bash, "-n", str(target)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
                if result.returncode:
                    detail = (result.stderr or result.stdout).strip()
                    raise RuntimeError(
                        "Loi cu phap Bash trong %s: %s" % (name, detail)
                    )
            else:
                raise RuntimeError(
                    "Khong co bo kiem tra cu phap cho file: " + name
                )

def backup_file(path: Path):
    if not path.exists():
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = BACKUP_ROOT / stamp
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / path.name
    shutil.copy2(path, dest)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    print("BACKUP:", dest)

def atomic_write(path: Path, raw: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

def status():
    state = load_state()
    print("Repo:", REPO)
    print("Branch:", BRANCH)
    print("Local:", ROOT)
    for name in ALLOW:
        path = ROOT / name
        if not path.is_file():
            print("MISSING ", name)
            continue
        local_hash = sha256(path.read_bytes())
        previous = state.get(name, {})
        mark = "CHUA DONG BO" if not previous else (
            "KHONG DOI" if local_hash == previous.get("local_sha256") else "LOCAL SUA"
        )
        print("%-18s %s" % (mark, name))
    print("State:", "co" if state else "chua co")

def pull(force_conflicts: bool = False):
    state = load_state()
    remote = {}
    print("Dang doc %d file tren GitHub..." % len(ALLOW))
    for name in ALLOW:
        remote[name] = remote_file(name)
    syntax_check({name: item[0] for name, item in remote.items()})
    conflicts = []
    writes = []
    for name, (raw, remote_sha) in remote.items():
        path = ROOT / name
        local_raw = path.read_bytes() if path.exists() else None
        local_hash = sha256(local_raw) if local_raw is not None else None
        old = state.get(name)
        if local_raw == raw:
            writes.append((name, raw, remote_sha))
            continue
        if old and local_hash != old.get("local_sha256") and remote_sha != old.get("remote_sha"):
            if force_conflicts:
                print("BACKUP VA THAY BAN GITHUB:", name)
                writes.append((name, raw, remote_sha))
            else:
                conflicts.append(name)
            continue
        if old and local_hash != old.get("local_sha256") and remote_sha == old.get("remote_sha"):
            print("GIU FILE LOCAL DA SUA, khong ghi de:", name)
            continue
        if not old and local_raw is not None:
            if force_conflicts:
                print("BACKUP VA THAY BAN GITHUB:", name)
                writes.append((name, raw, remote_sha))
            else:
                conflicts.append(name)
            continue
        writes.append((name, raw, remote_sha))
    if conflicts:
        print(
            "CAN DOI CHIEU THU CONG, tam bo qua file local de tranh ghi de: "
            + ", ".join(conflicts)
        )
    for name, raw, remote_sha in writes:
        path = ROOT / name
        if not path.exists() or path.read_bytes() != raw:
            backup_file(path)
            atomic_write(path, raw)
            print("PULL OK:", name)
        else:
            print("KHONG DOI:", name)
        state[name] = {"remote_sha": remote_sha, "local_sha256": sha256(raw)}
    save_state(state)
    print("PULL HOAN TAT. Khong chay code, khong goi API.")

def push():
    state = load_state()
    if not state:
        raise RuntimeError("Chua co moc dong bo. Hay chay 'pull' truoc khi push.")
    local = {}
    for name in ALLOW:
        path = ROOT / name
        if not path.is_file():
            raise RuntimeError("Thieu file local: " + name)
        raw = path.read_bytes()
        raw.decode("utf-8")
        if len(raw) > 900_000:
            raise RuntimeError("File qua lon: " + name)
        if any(pattern.search(raw) for pattern in SECRET_PATTERNS):
            raise RuntimeError("Phat hien chuoi giong secret trong " + name + "; tu choi push.")
        local[name] = raw
    syntax_check(local)
    changed = [name for name, raw in local.items()
               if sha256(raw) != state.get(name, {}).get("local_sha256")]
    if not changed:
        print("Khong co thay doi local de push.")
        return
    for name in changed:
        old = state.get(name, {})
        raw = local[name]
        remote_raw, remote_sha = remote_file(name)
        if remote_sha != old.get("remote_sha"):
            raise RuntimeError("XUNG DOT remote: " + name + ". Hay pull va doi chieu truoc.")
        if remote_raw == raw:
            state[name] = {"remote_sha": remote_sha, "local_sha256": sha256(raw)}
            continue
        payload = {
            "message": "Update Kaitun Draco AI Room: " + name,
            "content": base64.b64encode(raw).decode("ascii"),
            "sha": remote_sha,
            "branch": BRANCH,
        }
        path = "contents/" + urllib.parse.quote("kaitun-draco-room/" + name, safe="/")
        result = api("PUT", path, payload)
        new_sha = result.get("content", {}).get("sha")
        if not new_sha:
            raise RuntimeError("GitHub khong tra SHA sau khi push " + name)
        state[name] = {"remote_sha": new_sha, "local_sha256": sha256(raw)}
        save_state(state)
        print("PUSH OK:", name)
    save_state(state)
    print("PUSH HOAN TAT. Chi cap nhat nhanh " + BRANCH + ".")

def main():
    parser = argparse.ArgumentParser(description="Dong bo AI Room voi GitHub.")
    parser.add_argument("action", choices=("status", "pull", "push"))
    parser.add_argument(
        "--replace-conflicts",
        action="store_true",
        help="Backup local conflict files, then replace them with the GitHub branch version.",
    )
    args = parser.parse_args()
    try:
        if args.action == "status":
            status()
        elif args.action == "pull":
            pull(force_conflicts=args.replace_conflicts)
        else:
            push()
    except Exception as exc:
        print("DUNG AN TOAN:", exc, file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
