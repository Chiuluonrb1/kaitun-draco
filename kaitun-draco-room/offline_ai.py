#!/usr/bin/env python3
"""Offline fallback for Kaitun Draco AI Room.

Connects only to a loopback OpenAI-compatible server (for example llama.cpp
llama-server). No cloud endpoint, API key, or paid inference is used here.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import storage

DEFAULT_URL = "http://127.0.0.1:8080/v1/chat/completions"
DEFAULT_MODEL = "kaitun-local-qwen3"
DEFAULT_MODEL_PATH = Path.home() / "models" / "Qwen3-0.6B-Q4_K_M.gguf"
DEFAULT_SERVER_BIN = Path.home() / "llama.cpp" / "build" / "bin" / "llama-server"


def _default_server_binary() -> Path:
    """Prefer Termux's packaged Android build over locally compiled binaries.

    Termux's package builds disable GGML_NATIVE and ship matching CPU backend
    libraries. This avoids device-specific native-build crashes seen on some
    Android/Termux combinations. An explicit override remains authoritative.
    """
    override = os.environ.get("KDR_LLAMA_SERVER_BIN", "").strip()
    if override:
        return Path(override).expanduser()
    prefix = os.environ.get("PREFIX", "").strip()
    if prefix:
        packaged = Path(prefix) / "bin" / "llama-server"
        if packaged.is_file() and os.access(packaged, os.X_OK):
            return packaged
    return DEFAULT_SERVER_BIN
MAX_CONTEXT_BYTES = 10_000
_SERVER_LOCK = threading.Lock()
MAX_OUTPUT_TOKENS = 384
MAX_RESPONSE_BYTES = 2_000_000


def _configuration() -> tuple[str, str, int]:
    raw_url = os.environ.get("KDR_LOCAL_AI_URL", DEFAULT_URL).strip()
    parsed = urllib.parse.urlsplit(raw_url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError(
            "AI offline chỉ chấp nhận máy chủ trên chính điện thoại (127.0.0.1)."
        )
    path = parsed.path or "/v1/chat/completions"
    if path != "/v1/chat/completions":
        raise RuntimeError("Đường dẫn AI cục bộ phải là /v1/chat/completions.")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise RuntimeError("Cổng máy chủ AI cục bộ không hợp lệ.")
    endpoint = urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, path, "", "")
    )
    model = os.environ.get("KDR_LOCAL_MODEL", DEFAULT_MODEL).strip()
    if not model or len(model) > 128 or any(ch in model for ch in "\r\n"):
        raise RuntimeError("Tên model AI cục bộ không hợp lệ.")
    try:
        timeout = int(os.environ.get("KDR_LOCAL_TIMEOUT", "60"))
    except ValueError as exc:
        raise RuntimeError("KDR_LOCAL_TIMEOUT phải là số giây.") from exc
    timeout = max(5, min(timeout, 180))
    return endpoint, model, timeout


def status_summary() -> str:
    try:
        endpoint, model, timeout = _configuration()
        server_bin = _default_server_binary()
        model_path = Path(
            os.environ.get("KDR_LOCAL_MODEL_PATH", str(DEFAULT_MODEL_PATH))
        ).expanduser()
        installed = server_bin.is_file() and model_path.is_file()
        running = _is_server_healthy(endpoint)
        return (
            f"Model={model}; cài đặt={'có' if installed else 'chưa có'}; "
            f"máy chủ={'đang chạy' if running else 'chưa chạy'}; "
            f"endpoint={endpoint}; timeout={timeout}s."
        )
    except Exception as exc:
        return f"Cấu hình chưa hợp lệ: {exc}"


def _is_server_healthy(endpoint: str) -> bool:
    parsed = urllib.parse.urlsplit(endpoint)
    health_url = urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, "/health", "", "")
    )
    try:
        request = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(request, timeout=1.5) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def _startup_log_detail(log_path: Path, start_offset: int) -> str:
    """Read only this startup attempt's log tail; old attempts stay distinguishable."""
    try:
        with log_path.open("rb") as stream:
            stream.seek(max(0, start_offset))
            raw = stream.read()[-2400:]
        return raw.decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _ensure_local_server(endpoint: str, model: str, timeout: int) -> None:
    """Start the local llama.cpp server on demand, never on a non-loopback host."""
    if _is_server_healthy(endpoint):
        return

    parsed = urllib.parse.urlsplit(endpoint)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    server_bin = _default_server_binary()
    model_path = Path(
        os.environ.get("KDR_LOCAL_MODEL_PATH", str(DEFAULT_MODEL_PATH))
    ).expanduser()

    if server_bin.is_symlink() or not server_bin.is_file():
        raise RuntimeError(
            "Chưa cài llama-server. Chạy: bash setup_offline_termux.sh "
            "trong thư mục kaitun-draco-room."
        )
    if model_path.is_symlink() or not model_path.is_file():
        raise RuntimeError(
            "Chưa tải model offline Qwen3. Chạy: bash setup_offline_termux.sh "
            "trong thư mục kaitun-draco-room."
        )

    try:
        context = int(os.environ.get("KDR_LOCAL_CONTEXT", "1024"))
        threads = int(os.environ.get("KDR_LOCAL_THREADS", "1"))
        startup_timeout = int(os.environ.get("KDR_LOCAL_STARTUP_TIMEOUT", "120"))
    except ValueError as exc:
        raise RuntimeError("Cấu hình llama-server phải là số nguyên.") from exc
    context = max(512, min(context, 8192))
    threads = max(1, min(threads, 8))
    startup_timeout = max(10, min(startup_timeout, 240))

    with _SERVER_LOCK:
        if _is_server_healthy(endpoint):
            return
        log_dir = Path.home() / ".local" / "state" / "kaitun-draco-room"
        log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(log_dir, 0o700)
        except OSError:
            pass
        log_path = log_dir / "llama-server.log"
        try:
            start_offset = log_path.stat().st_size
        except OSError:
            start_offset = 0
        command = [
            str(server_bin), "-m", str(model_path),
            "--alias", model,
            "--host", host, "--port", str(port),
            "--parallel", "1",
            "-c", str(context), "-t", str(threads),
            "-b", "128", "-ub", "64",
        ]
        try:
            with log_path.open("ab") as log_stream:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log_stream,
                    stderr=subprocess.STDOUT,
                    cwd=str(Path.home()),
                    close_fds=True,
                    start_new_session=True,
                )
        except OSError as exc:
            raise RuntimeError("Không khởi động được llama-server: " + str(exc)) from exc

        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if _is_server_healthy(endpoint):
                return
            exit_code = process.poll()
            if exit_code is not None:
                detail = _startup_log_detail(log_path, start_offset)
                message = (
                    f"llama-server đã tự thoát trong lúc nạp model (mã thoát {exit_code})."
                )
                if detail:
                    message += " Nhật ký lần chạy này: " + detail[-1600:]
                else:
                    message += " Không có log mới; kiểm tra Android có dừng tiến trình vì thiếu RAM không."
                raise RuntimeError(message)
            time.sleep(1)

        detail = _startup_log_detail(log_path, start_offset)
        exit_code = process.poll()
        if exit_code is not None:
            message = f"llama-server đã thoát (mã {exit_code}) trước khi sẵn sàng."
        else:
            message = (
                f"llama-server chưa sẵn sàng sau {startup_timeout}s; tiến trình vẫn còn chạy."
            )
        if detail:
            message += " Nhật ký lần chạy này: " + detail[-1600:]
        else:
            message += " Không có log mới; kiểm tra dung lượng/RAM và file model."
        raise RuntimeError(message)


def _conversation() -> list[dict[str, str]]:
    history = storage.get_history(limit=30)
    selected: list[dict[str, str]] = []
    used = 0
    for item in reversed(history):
        sender = str(item.get("sender", "")).upper()
        if sender not in ("YOU", "GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL"):
            continue
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        role = "user" if sender == "YOU" else "assistant"
        encoded = content.encode("utf-8")
        remaining = MAX_CONTEXT_BYTES - used
        if remaining <= 0:
            break
        if len(encoded) > remaining:
            encoded = encoded[-remaining:]
            content = encoded.decode("utf-8", errors="ignore")
        selected.append({"role": role, "content": content})
        used += len(content.encode("utf-8"))
    selected.reverse()

    # Keep a valid chat-completion sequence and merge consecutive same-role turns.
    while selected and selected[0]["role"] != "user":
        selected.pop(0)
    merged: list[dict[str, str]] = []
    for item in selected:
        if merged and merged[-1]["role"] == item["role"]:
            merged[-1]["content"] += "\n\n" + item["content"]
        else:
            merged.append(dict(item))
    return merged


def ask(provider: str) -> tuple[str, float]:
    """Ask one local persona; returns (answer, elapsed_seconds), never a bill."""
    if provider not in ("openai", "gemini"):
        raise ValueError("Vai AI cục bộ không được hỗ trợ.")
    endpoint, model, timeout = _configuration()
    _ensure_local_server(endpoint, model, timeout)
    persona = (
        "ChatGPT" if provider == "openai" else "Gemini"
    )
    system = (
        f"Bạn là trợ lý AI cục bộ đang đóng vai trò {persona} trong nhóm chat. "
        f"Bạn đang chạy offline trên điện thoại, không phải dịch vụ {persona} chính thức "
        "trên đám mây. Trả lời bằng tiếng Việt tự nhiên, chính xác trong khả năng, "
        "nói rõ khi không chắc chắn; không giả vờ có Internet, dữ liệu mới, hoặc công cụ "
        "mà bạn không được cung cấp. Người dùng là Đại ca."
    )
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}] + _conversation(),
        "max_tokens": MAX_OUTPUT_TOKENS,
        "temperature": 0.6,
        "stream": False,
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(800).decode("utf-8", errors="replace")
        raise RuntimeError(f"Máy chủ AI cục bộ trả HTTP {exc.code}: {detail[:240]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            "Không gọi được máy chủ AI cục bộ sau khi đã khởi động. "
            "Kiểm tra nhật ký ~/.local/state/kaitun-draco-room/llama-server.log."
        ) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise RuntimeError("Phản hồi AI cục bộ vượt giới hạn 2 MB.")
    try:
        data = json.loads(raw.decode("utf-8"))
        choices = data.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        content = message.get("content", "")
        if isinstance(content, list):
            content = "\n".join(
                str(part.get("text", "")) for part in content
                if isinstance(part, dict) and part.get("text")
            )
        answer = str(content).strip()
    except (AttributeError, IndexError, TypeError, ValueError, UnicodeError) as exc:
        raise RuntimeError("Máy chủ AI cục bộ trả dữ liệu không hợp lệ.") from exc
    if not answer:
        raise RuntimeError("Model cục bộ không tạo được câu trả lời.")
    return answer, time.monotonic() - started


if __name__ == "__main__":
    print(status_summary())
