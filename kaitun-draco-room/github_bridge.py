#!/usr/bin/env python3
"""Guarded GitHub bridge for Kaitun Draco AI Room.

Only writes to bridge/kaitun-draco-room. Never writes to main.
The caller must provide a complete patch mapping after tests are run.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Mapping

REPO = "Chiuluonrb1/kaitun-draco"
BRANCH = "bridge/kaitun-draco-room"
TOKEN_FILE = Path.home() / ".config" / "kaitun-draco-bridge" / "github_token"
if not TOKEN_FILE.exists():
    TOKEN_FILE = Path.home() / "kaitun-draco-bridge" / "config" / "github_token"
PROJECT_PREFIX = "kaitun-draco-room/"
ALLOWED_FILES = {
    "budget.py", "budget_v2.py", "room.py", "secrets_store.py",
    "setup_keys.py", "storage.py", "ui_test.py", "sync.py",
    "github_bridge.py", "setup_github.py", "offline_ai.py",
    "tests/test_setup_github_clipboard.py", "setup_offline_termux.sh",
    "tests/test_budget_and_ai.py", "tests/test_offline_startup_diagnostics.py",
}
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
)

def read_token() -> str:
    if TOKEN_FILE.parent.is_symlink() or TOKEN_FILE.is_symlink() or not TOKEN_FILE.is_file():
        raise RuntimeError("Chua co GitHub token. Chay: python setup_github.py")
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token or len(token) > 4096:
        raise RuntimeError("GitHub token rong hoac khong hop le.")
    return token

def _api(method: str, path: str, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        "https://api.github.com/" + path.lstrip("/"),
        data=body,
        method=method,
        headers={
            "Authorization": "Bearer " + read_token(),
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Kaitun-Draco-Room-Guarded-Bridge",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read(2_000_000)
            if len(raw) >= 2_000_000:
                raise RuntimeError("GitHub response vuot gioi han.")
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read(1000).decode("utf-8", errors="replace")
        raise RuntimeError("GitHub HTTP %s: %s" % (exc.code, detail[:400])) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Khong ket noi duoc GitHub.") from exc

def _repo_path(suffix: str) -> str:
    owner, name = REPO.split("/", 1)
    return "repos/%s/%s/%s" % (owner, name, suffix.lstrip("/"))

def verify_connection() -> str:
    """Verify token can read the exact repository and target branch."""
    repo = _api("GET", _repo_path(""))
    if repo.get("full_name", "").lower() != REPO.lower():
        raise RuntimeError("Token khong truy cap dung repository.")
    branch = _api("GET", _repo_path("branches/" + urllib.parse.quote(BRANCH, safe="/")))
    head = branch.get("commit", {}).get("sha")
    if not isinstance(head, str) or len(head) != 40:
        raise RuntimeError("Khong doc duoc dau nhanh muc tieu.")
    return head

def list_allowed_files() -> list[str]:
    """List allowlisted project source files on the fixed branch."""
    head = verify_connection()
    tree = _api("GET", _repo_path("git/trees/" + head + "?recursive=1"))
    prefix = PROJECT_PREFIX
    return sorted(
        entry["path"][len(prefix):]
        for entry in tree.get("tree", [])
        if isinstance(entry.get("path"), str)
        and entry["path"].startswith(prefix)
        and entry["path"][len(prefix):] in ALLOWED_FILES
        and entry.get("type") == "blob"
    )


def read_allowed_file(path: str, start_line: int = 1, end_line: int = 300, max_chars: int = 24000) -> str:
    """Read one allowlisted source file; reject all other paths before network."""
    if not isinstance(path, str) or path not in ALLOWED_FILES:
        raise ValueError("Tu choi doc file ngoai danh sach cho phep.")
    if (
        isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1
        or isinstance(end_line, bool) or not isinstance(end_line, int)
        or end_line < start_line or end_line - start_line > 299
    ):
        raise ValueError("Pham vi doc file phai nam trong toi da 300 dong.")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int):
        raise ValueError("Gioi han doc file khong hop le.")
    max_chars = max(1000, min(max_chars, 24000))
    verify_connection()
    encoded_path = urllib.parse.quote(PROJECT_PREFIX + path, safe="/")
    data = _api(
        "GET",
        _repo_path("contents/" + encoded_path + "?ref=" + urllib.parse.quote(BRANCH, safe="")),
    )
    if data.get("type") != "file" or data.get("encoding") != "base64":
        raise RuntimeError("GitHub khong tra ve tep van ban hop le.")
    try:
        content = base64.b64decode(data.get("content", "")).decode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("Khong doc duoc tep UTF-8.") from exc
    selected = "\n".join(content.splitlines()[start_line - 1:end_line])
    if len(selected) > max_chars:
        return selected[:max_chars] + "\n[Da cat bot; hay doc pham vi nho hon.]"
    return selected


def validate_patch(files: Mapping[str, str]) -> dict[str, bytes]:
    if not isinstance(files, Mapping) or not files:
        raise ValueError("Patch rong.")
    clean: dict[str, bytes] = {}
    for name, content in files.items():
        if not isinstance(name, str) or name not in ALLOWED_FILES:
            raise ValueError("Tu choi file ngoai danh sach cho phep: " + str(name))
        if not isinstance(content, str):
            raise ValueError("Noi dung file phai la UTF-8 text.")
        raw = content.encode("utf-8")
        if len(raw) > 900_000:
            raise ValueError("File qua lon: " + name)
        decoded = content
        if any(pattern.search(decoded) for pattern in SECRET_PATTERNS):
            raise ValueError("Phat hien chuoi giong secret trong " + name)
        if name.endswith(".py"):
            compile(decoded, name, "exec")
        clean[PROJECT_PREFIX + name] = raw
    return clean

def run_offline_checks(project_root: Path | None = None) -> None:
    """Compile project Python files and run the offline unittest suite."""
    root = Path(project_root) if project_root is not None else Path(__file__).resolve().parent
    py_files = sorted(root.glob("*.py"))
    # Candidate tests run with a disposable HOME and a minimal environment.
    # This prevents them from loading the user's real API/GitHub keys or settings.
    sandbox_home = root / ".candidate-home"
    sandbox_home.mkdir(mode=0o700, exist_ok=True)
    env = {
        "HOME": str(sandbox_home),
        "TMPDIR": str(root),
        "TEMP": str(root),
        "TMP": str(root),
        "PATH": os.defpath,
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    python = sys.executable
    subprocess.run(
        [python, "-s", "-m", "py_compile",
         *[str(path) for path in py_files]],
        cwd=root, env=env, check=True, timeout=90,
    )
    subprocess.run(
        [python, "-s", "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=root, env=env, check=True, timeout=180,
    )

def run_candidate_checks(
    clean: Mapping[str, bytes], project_root: Path | None = None,
    source_files: Mapping[str, bytes] | None = None,
) -> None:
    """Test the exact candidate patch in an isolated, source-only workspace.

    Only allowlisted source and test files are copied. Runtime data, databases,
    credentials, exports, logs, and local configuration are never copied.
    """
    source_root = Path(project_root) if project_root is not None else Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="kaitun-draco-candidate-") as temporary:
        candidate_root = Path(temporary)
        if source_files is None:
            for relative in sorted(ALLOWED_FILES):
                source = source_root / relative
                if source.is_symlink() or not source.is_file():
                    continue
                destination = candidate_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(source.read_bytes())
        else:
            for relative, raw in source_files.items():
                if relative not in ALLOWED_FILES or not isinstance(raw, bytes):
                    raise ValueError("Snapshot nguon khong hop le.")
                destination = candidate_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(raw)

        for repository_path, raw in clean.items():
            if not repository_path.startswith(PROJECT_PREFIX):
                raise ValueError("Candidate path ngoai project prefix.")
            relative = repository_path[len(PROJECT_PREFIX):]
            if relative not in ALLOWED_FILES:
                raise ValueError("Candidate path ngoai danh sach cho phep.")
            destination = candidate_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)

        if not (candidate_root / "tests").is_dir():
            raise RuntimeError("Candidate khong co thu muc tests.")
        run_offline_checks(candidate_root)

def _read_branch_snapshot(head: str) -> dict[str, bytes]:
    """Fetch allowlisted baseline files from the exact GitHub commit being patched."""
    tree = _api("GET", _repo_path("git/trees/" + head + "?recursive=1"))
    entries = {
        item.get("path"): item.get("sha")
        for item in tree.get("tree", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    snapshot: dict[str, bytes] = {}
    for relative in sorted(ALLOWED_FILES):
        repository_path = PROJECT_PREFIX + relative
        blob_sha = entries.get(repository_path)
        if not blob_sha:
            continue
        blob = _api("GET", _repo_path("git/blobs/" + blob_sha))
        if blob.get("encoding") != "base64":
            raise RuntimeError("Khong doc duoc blob nguon: " + relative)
        try:
            snapshot[relative] = base64.b64decode(blob.get("content", ""), validate=False)
            snapshot[relative].decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("Blob nguon khong phai UTF-8: " + relative) from exc
    if "tests/test_budget_and_ai.py" not in snapshot:
        raise RuntimeError("Snapshot GitHub thieu bo test bat buoc.")
    return snapshot


def edit_and_commit(edits: list[dict[str, str]], message: str) -> str:
    """Apply exact, unique text replacements to branch files and safely commit."""
    if not isinstance(edits, list) or not edits or len(edits) > 12:
        raise ValueError("Danh sach edit phai co tu 1 den 12 muc.")
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}:
            raise ValueError("Moi edit can path, old va new.")
        if not isinstance(edit.get("path"), str) or edit["path"] not in ALLOWED_FILES:
            raise ValueError("Tu choi edit file ngoai danh sach cho phep.")
        if not isinstance(edit.get("old"), str) or not edit["old"] or not isinstance(edit.get("new"), str):
            raise ValueError("Noi dung edit khong hop le.")
        if len(edit["old"].encode("utf-8")) > 16000 or len(edit["new"].encode("utf-8")) > 16000:
            raise ValueError("Moi doan edit khong duoc vuot 16 KB.")
    head = verify_connection()
    snapshot = _read_branch_snapshot(head)
    changed: dict[str, str] = {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}:
            raise ValueError("Moi edit can path, old va new.")
        path, old, new = edit["path"], edit["old"], edit["new"]
        if not isinstance(path, str) or path not in ALLOWED_FILES:
            raise ValueError("Tu choi edit file ngoai danh sach cho phep.")
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError("Noi dung edit khong hop le.")
        if len(old.encode("utf-8")) > 16000 or len(new.encode("utf-8")) > 16000:
            raise ValueError("Moi doan edit khong duoc vuot 16 KB.")
        current = changed.get(path, snapshot.get(path, b"").decode("utf-8"))
        if old not in current or current.count(old) != 1:
            raise ValueError("Doan old phai xuat hien dung mot lan trong " + path)
        changed[path] = current.replace(old, new, 1)
    return commit_files(changed, message, expected_head=head)


def commit_files(files: Mapping[str, str], message: str, expected_head: str | None = None) -> str:
    """Test the patch against the live branch snapshot, then commit to that branch only."""
    if not isinstance(message, str) or not message.strip() or len(message) > 120:
        raise ValueError("Commit message rong hoac qua dai.")
    if any(pattern.search(message) for pattern in SECRET_PATTERNS):
        raise ValueError("Phat hien chuoi giong secret trong commit message.")
    clean = validate_patch(files)
    head = verify_connection()
    if expected_head is not None and head != expected_head:
        raise RuntimeError("Dau nhanh da thay doi; patch cu bi tu choi.")
    snapshot = _read_branch_snapshot(head)
    run_candidate_checks(clean, source_files=snapshot)

    # Refuse to write if another update landed while candidate tests were running.
    if verify_connection() != head:
        raise RuntimeError("Dau nhanh thay doi trong luc kiem tra; dung commit de tranh ghi de.")
    branch = _api("GET", _repo_path("git/ref/heads/" + urllib.parse.quote(BRANCH, safe="/")))
    if branch.get("object", {}).get("sha") != head:
        raise RuntimeError("Dau nhanh thay doi; dung commit de tranh ghi de.")

    blobs = []
    for path, raw in clean.items():
        blob = _api("POST", _repo_path("git/blobs"), {
            "content": base64.b64encode(raw).decode("ascii"),
            "encoding": "base64",
        })
        blobs.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})

    base_tree = _api("GET", _repo_path("git/commits/" + head)).get("tree", {}).get("sha")
    if not base_tree:
        raise RuntimeError("Khong doc duoc tree goc.")
    tree = _api("POST", _repo_path("git/trees"), {
        "base_tree": base_tree, "tree": blobs,
    })
    commit = _api("POST", _repo_path("git/commits"), {
        "message": message.strip(),
        "tree": tree["sha"],
        "parents": [head],
    })
    result = _api("PATCH", _repo_path("git/refs/heads/" + urllib.parse.quote(BRANCH, safe="/")), {
        "sha": commit["sha"], "force": False,
    })
    if result.get("object", {}).get("sha") != commit["sha"]:
        raise RuntimeError("GitHub chua xac nhan cap nhat nhanh.")
    return commit["sha"]


if __name__ == "__main__":
    try:
        head = verify_connection()
        print("GitHub: KET NOI THANH CONG")
        print("Repository:", REPO)
        print("Branch:", BRANCH)
        print("Head:", head)
        print("Chua sua file va chua tao commit.")
    except Exception as exc:
        print("GitHub: CHUA KET NOI DUOC:", exc)
        raise SystemExit(1)
