#!/usr/bin/env python3
import argparse, base64, fcntl, hashlib, json, logging, logging.handlers, os, pathlib, re, shutil, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

REPO = "Chiuluonrb1/kaitun-draco"
BRANCH = "bridge/house2-bootstrap"
API = "https://api.github.com"
ROOT = pathlib.Path.home() / "kaitun-draco-bridge"
TOKEN = ROOT / "config/github_token"
STAGE = ROOT / "staging"
REPORTS = ROOT / "reports"
LOGS = ROOT / "logs"
STATE = ROOT / "config/processed.json"
LOCK = ROOT / "config/runner.lock"
ALLOW = {"chiuluonrb.kaitun-draco.lua", "hrb_payload.bin.lua"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_META = 65536
MAX_SOURCE = 900000
MAX_INBOX_ITEMS = 50
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
POLL = 60

class BridgeError(Exception):
    pass

class ApiError(BridgeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"GitHub HTTP {status}")

def now():
    return datetime.now(timezone.utc).isoformat()

def runner_blob_sha():
    raw = pathlib.Path(__file__).read_bytes()
    header = b"blob " + str(len(raw)).encode("ascii") + b"\0"
    return hashlib.sha1(header + raw).hexdigest()

def ensure_local_dir(path, base):
    path = pathlib.Path(path)
    base = pathlib.Path(base)
    if base.is_symlink():
        raise BridgeError("Unsafe symbolic-link base directory")
    base = base.resolve()
    try:
        relative = path.relative_to(base)
    except ValueError:
        raise BridgeError("Local directory escaped its allowed root") from None
    current = base
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise BridgeError("Refusing symlink in local directory path")
        if current.exists():
            if not current.is_dir():
                raise BridgeError("Local path component is not a directory")
        else:
            current.mkdir()
        if not current.resolve().is_relative_to(base):
            raise BridgeError("Local directory escaped its allowed root")
    return current

def atomic_local_write(path, raw, base, mode=0o600):
    path = pathlib.Path(path)
    base = pathlib.Path(base)
    if base.is_symlink():
        raise BridgeError("Unsafe symbolic-link write root")
    base = base.resolve()
    try:
        path.parent.relative_to(base)
    except ValueError:
        raise BridgeError("Local write path escaped its allowed root") from None
    parent = ensure_local_dir(path.parent, base)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise BridgeError("Refusing unsafe local write target")
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        try:
            dir_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise

def setup():
    home = pathlib.Path.home()
    ensure_local_dir(ROOT, home)
    for p in (ROOT / "config", STAGE, REPORTS, LOGS):
        ensure_local_dir(p, ROOT)
    if not TOKEN.is_file() or TOKEN.is_symlink() or not TOKEN.read_text().strip():
        raise BridgeError("Token file missing, unsafe, or empty")
    if TOKEN.stat().st_mode & 0o077:
        raise BridgeError("Token file permissions must be 600")
    log_path = LOGS / "bridge.log"
    if log_path.is_symlink() or (log_path.exists() and not log_path.is_file()):
        raise BridgeError("Unsafe local log path")
    if LOCK.is_symlink() or (LOCK.exists() and not LOCK.is_file()):
        raise BridgeError("Unsafe local runner lock path")
    handler = logging.handlers.RotatingFileHandler(
        str(log_path), maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    logging.basicConfig(
        handlers=[handler],
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

def api(path, method="GET", payload=None):
    headers = {
        "Authorization": "Bearer " + TOKEN.read_text().strip(),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kaitun-Draco-Bridge"
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(API + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw.decode()) if raw else {}
    except urllib.error.HTTPError as e:
        raise ApiError(e.code) from None
    except (urllib.error.URLError, TimeoutError):
        raise BridgeError("GitHub connection failed or timed out") from None

def cpath(path, ref):
    return f"/repos/{REPO}/contents/{urllib.parse.quote(path, safe='/')}?{urllib.parse.urlencode({'ref': ref})}"

def decode_file(data, limit):
    if not isinstance(data, dict) or data.get("type") != "file":
        raise BridgeError("Remote item is not a regular file")
    size = data.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > limit:
        raise BridgeError("Remote file has an invalid or oversized declared length")
    encoded = data.get("content")
    if not isinstance(encoded, str):
        raise BridgeError("Remote file content is missing")
    compact = "".join(encoded.split())
    try:
        raw = base64.b64decode(compact, validate=True)
    except Exception:
        raise BridgeError("Invalid remote Base64") from None
    if not raw or len(raw) != size:
        raise BridgeError("Remote file length does not match its metadata")
    return raw

def branch_sha(branch):
    ref = urllib.parse.quote(branch, safe="")
    data = api(f"/repos/{REPO}/git/ref/heads/{ref}")
    if not isinstance(data, dict) or data.get("ref") != "refs/heads/" + branch:
        raise BridgeError("Branch reference mismatch")
    obj = data.get("object")
    sha = obj.get("sha") if isinstance(obj, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise BridgeError("Branch commit SHA is invalid")
    return sha

def safe_write(path, raw, base):
    atomic_local_write(path, raw, base)

def protocol_check():
    p = api(cpath("bridge/protocol-v1.json", BRANCH))
    raw = decode_file(p, MAX_META)
    data = json.loads(raw.decode("utf-8"))
    expected = {
        "protocol": "kaitun-draco-bridge",
        "version": 1,
        "repository": REPO,
        "default_branch": "main",
        "bridge_branch": BRANCH
    }
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in expected.items()):
        raise BridgeError("Protocol identity mismatch")
    policy = data.get("policy", {})
    safe = {
        "public_repository": True,
        "secrets_allowed": False,
        "automatic_live_overwrite": False,
        "tests_must_run_in_staging": True,
        "promotion_requires_user_approval": True
    }
    if any(policy.get(k) is not v for k, v in safe.items()):
        raise BridgeError("Unsafe protocol policy")
    spec = data.get("proposal", {})
    if set(spec.get("target_files_allowlist", [])) != ALLOW:
        raise BridgeError("Target allowlist mismatch")
    if spec.get("source_branch_format") != "bridge/proposals/<proposal_id>" or spec.get("max_file_bytes") != MAX_SOURCE:
        raise BridgeError("Proposal protocol mismatch")
    report = data.get("test_report", {})
    fields = {"protocol", "version", "proposal_id", "tested_at_utc", "result", "checks", "notes"}
    if set(report.get("required_fields", [])) != fields or set(report.get("result_values", [])) != {"passed", "failed", "blocked"}:
        raise BridgeError("Report schema mismatch")
    safe_write(STAGE / "house2-bootstrap/bridge/protocol-v1.json", raw, STAGE)

def state_load():
    if STATE.is_symlink():
        raise BridgeError("Local state path is an unsafe symbolic link")
    if not STATE.exists():
        return {"processed": {}}
    if not STATE.is_file():
        raise BridgeError("Local state path is not a regular file")
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("processed"), dict):
            raise ValueError
        for pid, item in data["processed"].items():
            if not isinstance(pid, str) or not ID_RE.fullmatch(pid) or not isinstance(item, dict):
                raise ValueError
            if item.get("result") not in {"passed", "failed", "blocked"}:
                raise ValueError
            source_commit = item.get("source_commit")
            if source_commit is not None and (
                not isinstance(source_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
            ):
                raise ValueError
            manifest_sha = item.get("manifest_blob_sha")
            if manifest_sha is not None and (
                not isinstance(manifest_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", manifest_sha)
            ):
                raise ValueError
        return data
    except Exception:
        raise BridgeError("Local state file is invalid; preserve it for inspection") from None

def state_save(s):
    raw = json.dumps(s, indent=2).encode("utf-8")
    atomic_local_write(STATE, raw, ROOT)

def report_upload(report):
    path = f"bridge/outbox/{report['proposal_id']}.json"
    enc = urllib.parse.quote(path, safe="/")
    sha = None
    try:
        old = api(cpath(path, BRANCH))
        if old.get("type") == "file":
            sha = old.get("sha")
    except ApiError as e:
        if e.status != 404:
            raise
    raw = json.dumps(report, ensure_ascii=False, indent=2).encode()
    payload = {
        "message": "House 3 proposal report " + report["proposal_id"],
        "branch": BRANCH,
        "content": base64.b64encode(raw).decode()
    }
    if sha:
        payload["sha"] = sha
    api(f"/repos/{REPO}/contents/{enc}", "PUT", payload)
    check = decode_file(api(cpath(path, BRANCH)), MAX_META)
    if json.loads(check.decode()) != report:
        raise BridgeError("Report read-back verification failed")
    return path

def manifest_for(pid):
    remote = api(cpath(f"bridge/inbox/{pid}/proposal.json", BRANCH))
    raw = decode_file(remote, MAX_META)
    manifest_sha = remote.get("sha")
    if not isinstance(manifest_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", manifest_sha):
        raise BridgeError("Manifest blob SHA is invalid")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except Exception:
        raise BridgeError("Manifest is not valid UTF-8 JSON") from None
    required = {
        "protocol", "version", "proposal_id", "created_at_utc",
        "source_branch", "target_files", "change_summary"
    }
    if not isinstance(manifest, dict) or not required.issubset(manifest):
        raise BridgeError("Manifest fields missing")
    if not isinstance(manifest.get("proposal_id"), str) or not ID_RE.fullmatch(manifest["proposal_id"]) or manifest["proposal_id"] != pid:
        raise BridgeError("Proposal ID invalid or does not match folder")
    if manifest.get("protocol") != "kaitun-draco-bridge" or manifest.get("version") != 1:
        raise BridgeError("Manifest protocol mismatch")
    if manifest.get("source_branch") != "bridge/proposals/" + pid:
        raise BridgeError("Source branch mismatch")
    targets = manifest.get("target_files")
    if (
        not isinstance(targets, list) or not targets or len(targets) > len(ALLOW)
        or any(not isinstance(item, str) or item not in ALLOW for item in targets)
        or len(set(targets)) != len(targets)
    ):
        raise BridgeError("Target paths invalid or not allowlisted")
    summary = manifest.get("change_summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 1000:
        raise BridgeError("Change summary invalid")
    timestamp = manifest.get("created_at_utc")
    if not isinstance(timestamp, str):
        raise BridgeError("Timestamp must be an ISO-8601 UTC string")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        raise BridgeError("Timestamp is not ISO-8601") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise BridgeError("Timestamp must include a UTC timezone")
    return manifest, manifest_sha

def static_check(files):
    compiler = shutil.which("luau-compile")
    if not compiler:
        return "blocked", ["luau-compile missing; no standard Lua parser substituted"]
    checks = []
    for f in files:
        try:
            r = subprocess.run([compiler, str(f)], capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            return "blocked", ["Luau compiler timed out"]
        except OSError:
            return "blocked", ["Luau compiler could not start"]
        if r.returncode:
            return "failed", ["Luau static compilation failed for " + f.name]
        checks.append("Luau static compilation passed for " + f.name)
    return "passed", checks

def make_report(pid, result, checks, notes, source=None, commit=None, files=None, manifest_sha=None):
    return {
        "protocol": "kaitun-draco-bridge",
        "version": 1,
        "proposal_id": pid,
        "tested_at_utc": now(),
        "result": result,
        "checks": checks,
        "notes": notes,
        "source_branch": source,
        "source_commit": commit,
        "manifest_blob_sha": manifest_sha,
        "files": files or [],
        "execution_performed": False,
        "main_modified": False,
        "live_script_modified": False
    }

def process(pid, state, retry):
    if not isinstance(pid, str) or not ID_RE.fullmatch(pid):
        print("PROPOSAL_BLOCKED_INVALID_ID")
        return "blocked"
    source = commit = manifest_sha = None
    files = []
    try:
        manifest, manifest_sha = manifest_for(pid)
        source = manifest["source_branch"]
        commit = branch_sha(source)
        old = state["processed"].get(pid)
        if (
            not retry and isinstance(old, dict)
            and old.get("result") == "passed"
            and old.get("source_commit") == commit
            and old.get("manifest_blob_sha") == manifest_sha
        ):
            print("ALREADY_PROCESSED:", pid)
            return "passed"
        folder = STAGE / "proposals" / pid / commit[:12]
        ensure_local_dir(folder, STAGE)
        staged = []
        for target in manifest["target_files"]:
            remote_file = api(cpath(target, commit))
            raw = decode_file(remote_file, MAX_SOURCE)
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                raise BridgeError("Candidate file is not valid UTF-8") from None
            dest = folder / pathlib.Path(target).name
            safe_write(dest, raw, folder)
            blob_sha = remote_file.get("sha")
            if not isinstance(blob_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", blob_sha):
                raise BridgeError("Candidate Git blob SHA is invalid")
            files.append({"path": target, "bytes": len(raw), "blob_sha": blob_sha})
            staged.append(dest)
        result, compiler_checks = static_check(staged)
        checks = [
            "manifest_valid", "source_branch_valid", "source_commit_pinned",
            "target_paths_allowlisted", "files_staged", "candidate_code_not_executed"
        ] + compiler_checks
        notes = [
            "Static checks only; candidate code was never executed.",
            "A passed result is not runtime validation or promotion approval.",
            "main and live Kaitun Draco files were not modified."
        ]
        report = make_report(pid, result, checks, notes, source, commit, files, manifest_sha)
    except ApiError as e:
        result = "blocked" if e.status in (403, 404, 409, 422, 429) or e.status >= 500 else "failed"
        report = make_report(
            pid, result, ["proposal_processing_started"],
            [f"GitHub API could not provide a proposal resource (HTTP {e.status})."],
            source, commit, files, manifest_sha
        )
    except BridgeError as e:
        report = make_report(
            pid, "failed", ["proposal_processing_started"],
            ["Validation or staging failed: " + str(e)],
            source, commit, files, manifest_sha
        )
    except Exception:
        logging.exception("Proposal processing failed: %s", pid)
        report = make_report(
            pid, "failed", ["proposal_processing_started"],
            ["Internal error; details remain in local log."],
            source, commit, files, manifest_sha
        )
    local = REPORTS / (pid + ".json")
    raw_report = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_local_write(local, raw_report, ROOT)
    remote = report_upload(report)
    state["processed"][pid] = {
        "source_commit": commit,
        "manifest_blob_sha": manifest_sha,
        "result": report["result"],
        "report_path": remote,
        "reported_at_utc": report["tested_at_utc"]
    }
    state_save(state)
    print("PROPOSAL_RESULT:", report["result"])
    print("REPORT_UPLOADED_VERIFIED:", remote)
    return report["result"]

def health_report_upload(report):
    path = "bridge/outbox/house3-health.json"
    enc = urllib.parse.quote(path, safe="/")
    sha = None
    try:
        old = api(cpath(path, BRANCH))
        if old.get("type") == "file":
            sha = old.get("sha")
    except ApiError as e:
        if e.status != 404:
            raise
    raw = json.dumps(report, ensure_ascii=False, indent=2).encode()
    payload = {
        "message": "House 3 health report " + report["checked_at_utc"],
        "branch": BRANCH,
        "content": base64.b64encode(raw).decode()
    }
    if sha:
        payload["sha"] = sha
    api(f"/repos/{REPO}/contents/{enc}", "PUT", payload)
    check = decode_file(api(cpath(path, BRANCH)), MAX_META)
    if json.loads(check.decode()) != report:
        raise BridgeError("Health report read-back verification failed")
    return path

def health_upload_due(report):
    if report.get("scan_result") != "passed":
        return True
    state_path = ROOT / "config/health-last-upload.json"
    if state_path.is_symlink():
        raise BridgeError("Unsafe health heartbeat state symlink")
    if not state_path.exists():
        return True
    if not state_path.is_file():
        raise BridgeError("Unsafe health heartbeat state path")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(state["uploaded_at_utc"])
        current = datetime.fromisoformat(report["checked_at_utc"])
        elapsed = (current - last).total_seconds()
        return elapsed < 0 or elapsed >= 300
    except BridgeError:
        raise
    except Exception:
        return True

def save_health_upload_time(timestamp):
    state_path = ROOT / "config/health-last-upload.json"
    raw = json.dumps({"uploaded_at_utc": timestamp}).encode("utf-8")
    atomic_local_write(state_path, raw, ROOT)

def scan(retry=False, watch=False):
    started = now()
    result = "passed"
    error = None
    proposal_count = 0
    outcomes = {"passed": 0, "failed": 0, "blocked": 0}
    checks = []
    print("HOUSE3_SCAN_START")
    try:
        protocol_check()
        checks.append("protocol_valid")
        print("PROTOCOL_VALID")
        try:
            listing = api(cpath("bridge/inbox", BRANCH))
        except ApiError as e:
            if e.status != 404:
                raise
            listing = []
        if not isinstance(listing, list) or any(not isinstance(item, dict) for item in listing):
            raise BridgeError("Inbox is not a valid directory listing")
        ids = sorted(
            item["name"] for item in listing
            if item.get("type") == "dir" and isinstance(item.get("name"), str)
        )
        if len(ids) > MAX_INBOX_ITEMS:
            raise BridgeError("Inbox exceeds the configured proposal-folder limit")
        proposal_count = len(ids)
        checks.append("inbox_read")
        if not ids:
            print("NO_PROPOSALS_IN_INBOX")
        else:
            state = state_load()
            for pid in ids:
                outcome = process(pid, state, retry)
                if outcome in outcomes:
                    outcomes[outcome] += 1
            checks.append("proposal_processing_completed")
            checks.append("proposal_results_evaluated")
            if outcomes["failed"] or outcomes["blocked"]:
                result = "failed"
                error = (
                    "Proposal processing was not fully passed: "
                    f"passed={outcomes['passed']}, failed={outcomes['failed']}, blocked={outcomes['blocked']}"
                )
        print("HOUSE3_SCAN_COMPLETE")
    except Exception as e:
        result = "failed"
        error = type(e).__name__ + ": " + str(e)[:500]
        logging.exception("House 3 scan failed")
        print("SCAN_ERROR:", error)
    report = {
        "protocol": "kaitun-draco-house3-health",
        "version": 1,
        "checked_at_utc": now(),
        "scan_started_at_utc": started,
        "scan_result": result,
        "watch_mode": bool(watch),
        "poll_seconds": POLL if watch else None,
        "proposals_seen": proposal_count,
        "proposal_results": outcomes,
        "checks": checks,
        "error": error,
        "python_version": sys.version.split()[0],
        "runner_blob_sha": runner_blob_sha(),
        "execution_performed": False,
        "main_modified": False,
        "live_script_modified": False
    }
    local = REPORTS / "house3-health.json"
    raw_report = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_local_write(local, raw_report, ROOT)
    try:
        if health_upload_due(report):
            remote = health_report_upload(report)
            save_health_upload_time(report["checked_at_utc"])
            print("[SUCCESS] HOUSE3_HEALTH_REPORTED:", remote)
        else:
            print("[INFO] HOUSE3_HEARTBEAT_THROTTLED: next upload within 300 seconds")
    except Exception as e:
        logging.exception("House 3 health report upload failed")
        print("[ERROR] HOUSE3_HEALTH_REPORT_UPLOAD_FAILED:", type(e).__name__)
        raise BridgeError("Health report could not be uploaded and verified") from None
    if result != "passed":
        raise BridgeError("House 3 scan failed; see the verified health report")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true", help="poll every 60 seconds")
    parser.add_argument("--retry", action="store_true", help="reprocess already-seen proposals")
    args = parser.parse_args()
    setup()
    lock_fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(lock_fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("HOUSE3_ALREADY_RUNNING")
            return 2
        if not args.watch:
            scan(args.retry, watch=False)
            return 0
        print("HOUSE3_WATCH_ACTIVE; Ctrl+C stops it")
        try:
            while True:
                try:
                    scan(args.retry, watch=True)
                except Exception as e:
                    logging.exception("Watch scan failed")
                    print("SCAN_ERROR:", str(e))
                time.sleep(POLL)
        except KeyboardInterrupt:
            print("HOUSE3_WATCH_STOPPED")
            return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        logging.exception("House 3 fatal error")
        print("HOUSE3_FATAL_ERROR:", str(e))
        sys.exit(1)
