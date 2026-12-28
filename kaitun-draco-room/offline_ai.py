#!/usr/bin/env python3
"""Offline fallback for Kaitun Draco AI Room.

Connects only to a loopback OpenAI-compatible server (for example llama.cpp
llama-server). No cloud endpoint, API key, or paid inference is used here.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import storage

DEFAULT_URL = "http://127.0.0.1:8080/v1/chat/completions"
DEFAULT_MODEL = "local-model"
MAX_CONTEXT_BYTES = 10_000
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
        return f"Model={model}; endpoint={endpoint}; timeout={timeout}s."
    except Exception as exc:
        return f"Cấu hình chưa hợp lệ: {exc}"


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
            "Chưa kết nối được llama-server ở 127.0.0.1:8080. "
            "Cần cài model GGUF và khởi động llama-server trước."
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
