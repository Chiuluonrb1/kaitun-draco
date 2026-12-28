#!/usr/bin/env python3
"""Controlled, approval-gated updater for the local House 3 bridge runner."""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import py_compile
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

REPO = "Chiuluonrb1/kaitun-draco"
BRANCH = "bridge/house2-bootstrap"
API = "https://api.github.com"
ROOT = pathlib.Path.home() / "kaitun-draco-bridge"
TOKEN = ROOT / "config/github_token"
RUNNER = ROOT / "bridge.py"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_BYTES = 300_000

class UpdateError(Exception):
    pass

def ensure_dirs(base, *parts):
    base = pathlib.Path(base)
    if base.is_symlink():
        raise UpdateError("Unsafe symbolic-link root")
    base.mkdir(parents=True, exist_ok=True)
    current = base
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise UpdateError("Unsafe symbolic-link directory")
        if current.exists():
            if not current.is_dir():
                raise UpdateError("Unsafe non-directory path")
        else:
            current.mkdir()
        if not current.is_dir() or not current.resolve().is_relative_to(base.resolve()):
            raise UpdateError("Unsafe directory path")
    return current

def atomic_write(path, data, mode=0o600):
    path = pathlib.Path(path)
    if path.is_symlink():
        raise UpdateError("Refusing symbolic-link target")
    temp = path.with_name(path.name + ".new")
    if temp.exists() or temp.is_symlink():
        raise UpdateError("Safe temporary path already exists")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise

def api(path, method="GET", payload=None):
    if not TOKEN.is_file() or TOKEN.is_symlink():
        raise UpdateError("Local token file missing or unsafe")
    if TOKEN.stat().st_mode & 0o077:
        raise UpdateError("Local token file permissions must be 600")
    token = TOKEN.read_text(encoding="utf-8").strip()
    if not token:
        raise UpdateError("Local token file is empty")
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kaitun-Draco-House3-Updater"
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(API + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        raise UpdateError("GitHub API returned HTTP " + str(exc.code)) from None
    except (urllib.error.URLError, TimeoutError):
        raise UpdateError("GitHub connection failed or timed out") from None

def content_path(path):
    return "/repos/" + REPO + "/contents/" + urllib.parse.quote(path, safe="/") + "?" + urllib.parse.urlencode({"ref": BRANCH})

def get_file(path, limit=MAX_BYTES):
    data = api(content_path(path))
    if not isinstance(data, dict) or data.get("type") != "file":
        raise UpdateError("Remote item is not a regular file: " + path)
    size = data.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > limit:
        raise UpdateError("Remote file has an invalid or oversized declared length: " + path)
    encoded = data.get("content")
    if not isinstance(encoded, str):
        raise UpdateError("Remote file content is missing: " + path)
    compact = "".join(encoded.split())
    try:
        raw = base64.b64decode(compact, validate=True)
    except Exception:
        raise UpdateError("Remote file has invalid Base64: " + path) from None
    if not raw or len(raw) != size:
        raise UpdateError("Remote file length does not match its metadata: " + path)
    return raw

def load_manifest(update_id):
    if not ID_RE.fullmatch(update_id):
        raise UpdateError("Invalid update ID")
    raw = get_file("bridge/updates/inbox/" + update_id + "/update.json", 65536)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except Exception:
        raise UpdateError("Update manifest is not valid JSON") from None
    expected = {
        "protocol": "kaitun-draco-bridge-update",
        "version": 1,
        "update_id": update_id,
        "target_path": "bridge.py",
        "candidate_path": "bridge/updates/" + update_id + "/bridge.py"
    }
    if not isinstance(manifest, dict) or any(manifest.get(k) != v for k, v in expected.items()):
        raise UpdateError("Manifest identity or target path mismatch")
    digest = manifest.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise UpdateError("Manifest SHA-256 is invalid")
    summary = manifest.get("change_summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 1000:
        raise UpdateError("Manifest change summary is invalid")
    return manifest

def report_upload(update_id, report):
    path = "bridge/updates/outbox/" + update_id + ".json"
    encoded_path = urllib.parse.quote(path, safe="/")
    sha = None
    try:
        old = api(content_path(path))
        if old.get("type") == "file":
            sha = old.get("sha")
    except UpdateError as exc:
        if "HTTP 404" not in str(exc):
            raise
    raw = json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8")
    payload = {
        "message": "House 3 updater report " + update_id,
        "branch": BRANCH,
        "content": base64.b64encode(raw).decode("ascii")
    }
    if sha:
        payload["sha"] = sha
    api("/repos/" + REPO + "/contents/" + encoded_path, "PUT", payload)
    check = get_file(path, 65536)
    if json.loads(check.decode("utf-8")) != report:
        raise UpdateError("Update report read-back verification failed")
    return path

def main():
    parser = argparse.ArgumentParser(description="Approval-gated House 3 bridge updater")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="check a named update without applying it")
    group.add_argument("--apply", metavar="UPDATE_ID", help="apply exactly this update after explicit user approval")
    parser.add_argument("--id", dest="check_id", help="update ID used with --check")
    args = parser.parse_args()

    if args.check and not args.check_id:
        parser.error("--check requires --id UPDATE_ID")
    update_id = args.apply if args.apply else args.check_id
    manifest = load_manifest(update_id)
    candidate = get_file(manifest["candidate_path"])
    actual = hashlib.sha256(candidate).hexdigest()
    if actual != manifest["sha256"]:
        raise UpdateError("Candidate SHA-256 mismatch; local runner was not changed")

    stage_dir = ensure_dirs(ROOT, "staging", "updates", update_id)
    staged = stage_dir / "bridge.py"
    atomic_write(staged, candidate)
    staged_check = stage_dir / ("candidate-" + actual[:12] + ".pyc")
    if staged_check.is_symlink():
        raise UpdateError("Unsafe candidate syntax-check path")
    if staged_check.exists():
        staged_check.unlink()
    try:
        py_compile.compile(str(staged), cfile=str(staged_check), doraise=True)
    except (py_compile.PyCompileError, OSError):
        raise UpdateError("Candidate Python syntax check failed; local runner was not changed") from None

    if args.check:
        print("UPDATE_CHECK_OK:", update_id)
        print("SHA256:", actual)
        print("TARGET: ~/kaitun-draco-bridge/bridge.py")
        print("NOT_APPLIED: approval required; run --apply only after reviewing the update")
        return 0

    if not RUNNER.is_file() or RUNNER.is_symlink():
        raise UpdateError("Installed runner missing or unsafe")
    backups = ensure_dirs(ROOT, "backups", "bridge-updates")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backups / ("bridge.py." + stamp + ".bak")
    old = RUNNER.read_bytes()
    atomic_write(backup, old)
    temp = ROOT / ("bridge.py.update-" + stamp)
    atomic_write(temp, candidate)
    os.chmod(temp, 0o700)
    os.replace(temp, RUNNER)

    installed_check = stage_dir / ("installed-" + actual[:12] + ".pyc")
    if installed_check.is_symlink():
        rollback = ROOT / ("bridge.py.rollback-" + stamp)
        atomic_write(rollback, old)
        os.replace(rollback, RUNNER)
        raise UpdateError("Unsafe installed syntax-check path; previous version restored")
    if installed_check.exists():
        installed_check.unlink()
    try:
        py_compile.compile(str(RUNNER), cfile=str(installed_check), doraise=True)
    except (py_compile.PyCompileError, OSError):
        rollback = ROOT / ("bridge.py.rollback-" + stamp)
        atomic_write(rollback, old)
        os.replace(rollback, RUNNER)
        raise UpdateError("Installed runner failed syntax check; previous version restored") from None

    report = {
        "protocol": "kaitun-draco-bridge-update",
        "version": 1,
        "update_id": update_id,
        "result": "applied",
        "target": "bridge.py",
        "sha256": actual,
        "backup": backup.relative_to(ROOT).as_posix(),
        "applied_at_utc": datetime.now(timezone.utc).isoformat(),
        "syntax_check": "passed",
        "live_game_scripts_modified": False
    }
    try:
        remote = report_upload(update_id, report)
    except Exception:
        rollback = ROOT / ("bridge.py.rollback-" + stamp)
        atomic_write(rollback, old)
        os.replace(rollback, RUNNER)
        raise UpdateError("Update report could not be verified; previous runner restored") from None
    print("UPDATE_APPLIED:", update_id)
    print("BACKUP_CREATED:", backup)
    print("REPORT_UPLOADED_VERIFIED:", remote)
    print("RESTART_RUNNER_TO_USE_NEW_VERSION")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except UpdateError as exc:
        print("UPDATE_BLOCKED:", str(exc))
        raise SystemExit(1)
