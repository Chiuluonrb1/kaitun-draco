#!/usr/bin/env python3
"""Kaitun Draco AI Room: persistent group chat with budget-guarded GPT/Gemini."""
from __future__ import annotations

import json
import queue
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import os
import shutil
import subprocess
import sys
import threading
import zipfile
import xml.etree.ElementTree as ET
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from decimal import Decimal
from typing import Any

from prompt_toolkit import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.data_structures import Point
from prompt_toolkit.layout.containers import HSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import TextArea

import budget
import secrets_store
import storage
import offline_ai

TITLE = "NHÓM 2 THẰNG TAY SAI"
OPENAI_MODEL = "gpt-6-luna"
GEMINI_MODEL = "gemini-3.8-flash"
USD_TO_VND_BUFFERED = 30_000
TOTAL_BUDGET_VND = 100_000
SAFETY_RESERVE_VND = 15_000
ACTIVE_BUDGET_VND = TOTAL_BUDGET_VND - SAFETY_RESERVE_VND
MAX_OUTPUT_TOKENS = 512
MAX_CONTEXT_BYTES = 12_000
MAX_ARCHIVE_ENTRIES = 2_000
MAX_ARCHIVE_UNPACKED_BYTES = 50_000_000
MAX_OFFICE_XML_MEMBER_BYTES = 12_000_000
HTTP_TIMEOUT_SECONDS = 45
SYSTEM_PROMPT = (
    "Bạn là thành viên của Nhóm 2 thằng tay sai. "
    "Đại ca là người dùng. Trả lời bằng tiếng Việt tự nhiên, hữu ích, "
    "đi thẳng vào vấn đề. Bạn đang trò chuyện nhóm với một AI khác; "
    "có thể phản biện lịch sự và bổ sung ý kiến. Không giả vờ là AI còn lại. "
    "Bạn có công cụ GitHub để liệt kê và đọc các file mã nguồn được cho phép, "
    "và gửi patch để kiểm tra rồi commit lên nhánh bridge/kaitun-draco-room. "
    "Khi Đại ca yêu cầu rà soát/sửa repository, hãy liệt kê file rồi đọc đúng phạm vi trước, không đoán nội dung. "
    "Ưu tiên github_edit_files với đoạn old khớp duy nhất cho sửa đổi nhỏ; chỉ dùng github_commit_patch "
    "khi cần thay toàn bộ file. Chỉ commit patch hoàn chỉnh; bridge sẽ quét secret, compile và chạy "
    "toàn bộ test trên đúng snapshot GitHub trước khi ghi commit. Báo đúng SHA nếu commit thành công; "
    "không tuyên bố thành công nếu công cụ trả lỗi. Không đọc khóa, dữ liệu cá nhân, database, log, "
    "export hoặc tìm cách sửa nhánh main. "
    "Khi được yêu cầu tạo tệp, hãy xuất khối <<FILE: ten.ext>> rồi nội dung rồi <<END FILE>>. "
    "Chỉ xuất tệp văn bản/mã nguồn như txt, md, py, js, json, csv, html, css, xml, yaml, sh, lua; "
    "không giả dạng nội dung văn bản thành PDF/DOCX/XLSX nhị phân."
)

messages: list[dict[str, Any]] = []
messages_lock = threading.RLock()
task_queue: queue.Queue[str | None] = queue.Queue()
stop_event = threading.Event()
debate_active = threading.Event()
debate_interrupt = threading.Event()
app: Application | None = None
chat_box: TextArea | None = None
message_view: Window | None = None
follow_latest = True
worker_thread: threading.Thread | None = None


class ProviderHTTPError(RuntimeError):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail
        super().__init__(f"HTTP {status}: {detail}")


def current_timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_budget_configuration() -> None:
    """Apply published standard token rates and keep a 15,000đ safety buffer."""
    budget.initialize()
    if budget.get_limit() > ACTIVE_BUDGET_VND:
        budget.set_limit(ACTIVE_BUDGET_VND)

    # OpenAI standard API pricing for gpt-6-luna: $0.10 input / $0.50 output
    # per million tokens. Exchange rate is deliberately padded to 30,000 VND/USD.
    budget.configure_price(
        "openai", OPENAI_MODEL, 0.10, 0.50, USD_TO_VND_BUFFERED
    )

    # Google announced a scheduled Gemini 3.8 Flash rate change for 2027-01-01.
    # Do not use the old rate once the effective date arrives.
    if date.today() < date(2027, 1, 1):
        gemini_input, gemini_output = 0.75, 3.75
    else:
        gemini_input, gemini_output = 1.50, 7.50
    budget.configure_price(
        "gemini", GEMINI_MODEL,
        gemini_input, gemini_output, USD_TO_VND_BUFFERED
    )


def load_history() -> None:
    global messages
    messages = storage.get_history(limit=250)


def add_message(sender: str, content: str) -> None:
    sender = str(sender).strip().upper()
    content = unicodedata.normalize("NFC", str(content))
    if sender in ("GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL"):
        content = capitalize_first_letter(content)
    if not content.strip():
        return

    created_at = current_timestamp()
    storage.save_message(sender, content)
    with messages_lock:
        messages.append({
            "sender": sender,
            "content": content,
            "created_at": created_at,
        })
    if app is not None:
        try:
            app.invalidate()
        except Exception:
            pass


def display_name(sender: str) -> str:
    names = {
        "YOU": "Đại ca có việc cần nhờ",
        "GPT": "ChatGPT",
        "GEMINI": "Gemini",
        "GPT_LOCAL": "ChatGPT",
        "GEMINI_LOCAL": "Gemini",
        "FILE": "Tệp đính kèm",
        "FILE_OUT": "Tệp tải về",
    }
    return names.get(sender, sender)


def format_timestamp(value: Any) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%H:%M:%S")
    except (ValueError, TypeError, OverflowError):
        return "--:--:--"


def capitalize_first_letter(value: str) -> str:
    """Uppercase the first alphabetic Unicode character without losing accents."""
    text = unicodedata.normalize("NFC", str(value))
    for index, char in enumerate(text):
        if char.isalpha():
            return text[:index] + char.upper() + text[index + 1:]
    return text


def _wrap_display_text(value: str, width: int) -> list[str]:
    """Wrap text by terminal display cells, preserving Vietnamese characters."""
    width = max(1, int(width))
    output: list[str] = []
    for paragraph in unicodedata.normalize("NFC", str(value)).splitlines() or [""]:
        words = paragraph.split()
        if not words:
            output.append("")
            continue
        line = ""
        for word in words:
            if get_cwidth(word) > width:
                if line:
                    output.append(line)
                    line = ""
                piece = ""
                for char in word:
                    if piece and get_cwidth(piece + char) > width:
                        output.append(piece)
                        piece = char
                    else:
                        piece += char
                line = piece
                continue
            candidate = word if not line else line + " " + word
            if get_cwidth(candidate) <= width:
                line = candidate
            else:
                output.append(line)
                line = word
        if line:
            output.append(line)
    return output or [""]


def render_messages():
    """Render spacious participant messages and boxed, readable AI responses."""
    result = []
    with messages_lock:
        snapshot = list(messages[-250:])
    try:
        terminal_width = shutil.get_terminal_size((80, 24)).columns
    except (OSError, ValueError):
        terminal_width = 80
    box_width = max(24, min(68, terminal_width - 2))
    inner_width = box_width - 4
    horizontal = "─" * (box_width - 2)

    for item in snapshot:
        sender = str(item.get("sender", "SYSTEM")).strip().upper()
        content = unicodedata.normalize("NFC", str(item.get("content", "")))
        if sender in ("GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL"):
            content = capitalize_first_letter(content)
        if sender == "SYSTEM":
            # Show safe user-facing confirmations, but keep technical diagnostics hidden.
            if content.startswith(("Đã lưu lịch sử", "Đã xóa lịch sử", "Đã xóa tin nhắn")):
                result.append(("", "• " + content + "\n"))
            continue
        elif sender in ("YOU", "FILE", "FILE_OUT"):
            result.append(("class:you", "Tệp đính kèm" if sender == "FILE" else display_name(sender)))
            result.append(("", ":\n"))
            shown = content.splitlines()[0] if sender == "FILE" and content.splitlines() else content
            for line in _wrap_display_text(shown, max(12, terminal_width - 2)):
                result.append(("", "  " + line + "\n"))
        else:
            style_name = "class:gpt" if sender in ("GPT", "GPT_LOCAL") else "class:gemini"
            result.append((style_name, display_name(sender) + "\n"))
            result.append(("", "  ┌" + horizontal + "┐\n"))
            for line in _wrap_display_text(content, inner_width):
                padding = " " * max(0, inner_width - get_cwidth(line))
                result.append(("", "  │ " + line + padding + " │\n"))
            result.append(("", "  └" + horizontal + "┘\n"))
        result.append(("", "\n\n"))
    return result

def message_cursor_position() -> Point | None:
    """Follow new messages only while the user has not scrolled into history."""
    if not follow_latest:
        return None
    plain_text = "".join(fragment[1] for fragment in render_messages())
    last_line = plain_text.rsplit("\n", 1)[-1]
    return Point(x=len(last_line), y=plain_text.count("\n"))


def _budget_summary() -> str:
    status = budget.get_status()
    return (
        f"Ngân sách tháng {status['month']}: "
        f"đã dùng {status['spent_vnd']:,.0f}đ; "
        f"đang giữ chỗ {status['reserved_vnd']:,.0f}đ; "
        f"còn {status['remaining_vnd']:,.0f}đ trên hạn mức "
        f"{status['limit_vnd']:,.0f}đ. "
        f"15.000đ còn lại được giữ làm dự phòng trong tổng trần 100.000đ. "
        f"Phiếu chưa rõ kết quả API: {status['unknown_reservations']}."
    )


def _status_text() -> str:
    configured = secrets_store.configured_status()
    return (
        f"Khóa OpenAI: {'đã lưu' if configured['openai'] else 'chưa có'}; "
        f"khóa Gemini: {'đã lưu' if configured['gemini'] else 'chưa có'}.\n"
        f"Mô hình ChatGPT: {OPENAI_MODEL}; Gemini: {GEMINI_MODEL}.\n"
        + offline_ai.status_summary() + "\n"
        + _budget_summary()
    )


def _conversation(provider: str) -> list[dict[str, str]]:
    history = storage.get_history(limit=30)
    selected = []
    used = 0

    for item in reversed(history):
        sender = str(item.get("sender", "")).upper()
        if sender not in ("YOU", "FILE", "GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL"):
            continue
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        label = "Đại ca" if sender == "YOU" else ("Tệp đính kèm" if sender == "FILE" else display_name(sender))
        text = f"{label}: {content}"
        encoded_size = len(text.encode("utf-8"))
        if used + encoded_size > MAX_CONTEXT_BYTES:
            available = MAX_CONTEXT_BYTES - used
            if available <= 0:
                break
            raw = text.encode("utf-8")[-available:]
            text = raw.decode("utf-8", errors="ignore")
            encoded_size = len(text.encode("utf-8"))
        selected.append((sender, text))
        used += encoded_size
        if used >= MAX_CONTEXT_BYTES:
            break

    selected.reverse()
    if provider == "openai":
        result: list[dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]
        for sender, text in selected:
            role = "user" if sender == "YOU" else "assistant"
            if result and result[-1]["role"] == role and role != "system":
                result[-1]["content"] += "\n\n" + text
            else:
                result.append({"role": role, "content": text})
        return result

    # Gemini uses "model" for assistant turns and requires alternating roles.
    result = []
    for sender, text in selected:
        role = "user" if sender == "YOU" else "model"
        if result and result[-1]["role"] == role:
            result[-1]["parts"][0]["text"] += "\n\n" + text
        else:
            result.append({"role": role, "parts": [{"text": text}]})
    while result and result[0]["role"] != "user":
        result.pop(0)
    if not result:
        result = [{"role": "user", "parts": [{"text": "Xin chào."}]}]
    return result


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any]):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(
            request, timeout=HTTP_TIMEOUT_SECONDS
        ) as response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise RuntimeError("Phản hồi từ AI vượt giới hạn 2 MB.")
            data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        raise ProviderHTTPError(exc.code, detail[:500]) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            "Không xác định được kết quả kết nối; ngân sách sẽ giữ phiếu dự trù."
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError("AI trả về dữ liệu không hợp lệ.")
    return data, len(body)


def _openai_response(key: str, history: list[dict[str, str]]):
    payload = {
        "model": OPENAI_MODEL,
        "input": history,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
    }
    return _post_json(
        "https://api.openai.com/v1/responses",
        {
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        },
        payload,
    )


def _gemini_response(key: str, history: list[dict[str, Any]]):
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": history,
        "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
    }
    return _post_json(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + GEMINI_MODEL + ":generateContent",
        {
            "x-goog-api-key": key,
            "Content-Type": "application/json",
        },
        payload,
    )


def _extract_openai(data: dict[str, Any]):
    parts = []
    for item in data.get("output", []):
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for part in item.get("content", []):
            if isinstance(part, dict) and part.get("type") == "output_text":
                parts.append(str(part.get("text", "")))
    text = str(data.get("output_text", "")).strip() or "\n".join(parts).strip()
    usage = data.get("usage") or {}
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if not text or not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        raise RuntimeError("Phản hồi ChatGPT thiếu nội dung hoặc số token tính phí.")
    return text, input_tokens, output_tokens


def _extract_gemini(data: dict[str, Any]):
    candidates = data.get("candidates") or []
    parts = []
    if candidates and isinstance(candidates[0], dict):
        content = candidates[0].get("content") or {}
        for part in content.get("parts", []):
            if isinstance(part, dict) and part.get("text"):
                parts.append(str(part["text"]))
    text = "\n".join(parts).strip()
    usage = data.get("usageMetadata") or {}
    input_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    thinking_tokens = usage.get("thoughtsTokenCount", 0)
    total_tokens = usage.get("totalTokenCount")
    if output_tokens is None and total_tokens is not None:
        # totalTokenCount already includes candidate and thinking tokens.
        # Do not add thoughtsTokenCount a second time in this fallback path.
        output_tokens = max(
            0, int(total_tokens) - int(input_tokens or 0)
        )
        billed_output_tokens = output_tokens
    else:
        billed_output_tokens = (
            int(output_tokens or 0) + int(thinking_tokens or 0)
        )
    if (
        not text
        or not isinstance(input_tokens, int)
        or not isinstance(output_tokens, int)
    ):
        raise RuntimeError("Phản hồi Gemini thiếu nội dung hoặc số token tính phí.")
    return text, input_tokens, billed_output_tokens


GITHUB_FUNCTIONS = [
    {"name": "github_list_files",
     "description": "Liệt kê các file mã nguồn được phép trong repository Kaitun Draco trên nhánh bridge/kaitun-draco-room.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "github_read_file",
     "description": "Đọc tối đa 300 dòng của một file nguồn được phép. Truyền khoảng dòng để đọc file dài theo từng phần.",
     "parameters": {"type": "object",
                    "properties": {"path": {"type": "string"},
                                   "start_line": {"type": "integer", "minimum": 1},
                                   "end_line": {"type": "integer", "minimum": 1}},
                    "required": ["path", "start_line", "end_line"], "additionalProperties": False}},
    {"name": "github_edit_files",
     "description": "Sửa file bằng các thay thế văn bản chính xác {path, old, new}; mỗi đoạn old phải khớp duy nhất. Tự chạy kiểm tra patch rồi commit lên bridge/kaitun-draco-room, không thể sửa main.",
     "parameters": {"type": "object",
                    "properties": {"message": {"type": "string"},
                                   "edits": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {"path": {"type": "string"},
                                                      "old": {"type": "string"},
                                                      "new": {"type": "string"}},
                                       "required": ["path", "old", "new"],
                                       "additionalProperties": False}}},
                    "required": ["message", "edits"], "additionalProperties": False}},
    {"name": "github_commit_patch",
     "description": "Gửi patch dưới dạng danh sách file {path, content}. Chỉ commit lên bridge/kaitun-draco-room sau allowlist, quét secret, compile và toàn bộ unittest trên đúng patch. Không thể sửa main.",
     "parameters": {"type": "object",
                    "properties": {"message": {"type": "string"},
                                   "files": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                                       "required": ["path", "content"], "additionalProperties": False}}},
                    "required": ["message", "files"], "additionalProperties": False}},
]
MAX_GITHUB_TOOL_ROUNDS = 5
MAX_GITHUB_TOOL_CALLS = 8


def _openai_tool_config():
    return [{"type": "function", "name": item["name"],
             "description": item["description"], "parameters": item["parameters"],
             "strict": True} for item in GITHUB_FUNCTIONS]


def _gemini_schema(value):
    if isinstance(value, dict):
        return {key: _gemini_schema(item) for key, item in value.items()
                if key != "additionalProperties"}
    if isinstance(value, list):
        return [_gemini_schema(item) for item in value]
    return value


def _gemini_tool_config():
    return [{"functionDeclarations": [
        {"name": item["name"], "description": item["description"],
         "parameters": _gemini_schema(item["parameters"])} for item in GITHUB_FUNCTIONS
    ]}]



def _execute_github_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ValueError("Tham so cong cu phai la object.")
    import github_bridge
    if name == "github_list_files":
        if arguments:
            raise ValueError("Cong cu liet ke khong nhan tham so.")
        return {"branch": github_bridge.BRANCH, "files": github_bridge.list_allowed_files()}
    if name == "github_read_file":
        if set(arguments) != {"path", "start_line", "end_line"}:
            raise ValueError("Tham so doc file khong hop le.")
        return {
            "path": arguments["path"],
            "start_line": arguments["start_line"],
            "end_line": arguments["end_line"],
            "content": github_bridge.read_allowed_file(
                arguments["path"], arguments["start_line"], arguments["end_line"]
            ),
        }
    if name == "github_edit_files":
        if set(arguments) != {"message", "edits"}:
            raise ValueError("Tham so edit file khong hop le.")
        sha = github_bridge.edit_and_commit(arguments["edits"], arguments["message"])
        return {"committed": True, "branch": github_bridge.BRANCH, "commit": sha}
    if name == "github_commit_patch":
        if set(arguments) != {"message", "files"}:
            raise ValueError("Tham so patch khong hop le.")
        entries = arguments["files"]
        if not isinstance(entries, list) or not entries or len(entries) > len(github_bridge.ALLOWED_FILES):
            raise ValueError("Danh sach file patch khong hop le.")
        patch = {}
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"path", "content"}:
                raise ValueError("Moi muc patch phai co path va content.")
            path = entry["path"]
            if path in patch:
                raise ValueError("Patch bi lap duong dan file.")
            patch[path] = entry["content"]
        sha = github_bridge.commit_files(patch, arguments["message"])
        return {"committed": True, "branch": github_bridge.BRANCH, "commit": sha}
    raise ValueError("Cong cu GitHub khong duoc phep.")


def _provider_usage(provider: str, data: dict[str, Any]) -> tuple[int, int]:
    usage = data.get("usage") or {} if provider == "openai" else data.get("usageMetadata") or {}
    if provider == "openai":
        input_tokens, output_tokens = usage.get("input_tokens"), usage.get("output_tokens")
    else:
        input_tokens = usage.get("promptTokenCount")
        output_tokens = usage.get("candidatesTokenCount")
        thoughts = usage.get("thoughtsTokenCount", 0)
        total = usage.get("totalTokenCount")
        if output_tokens is None and total is not None:
            output_tokens = max(0, int(total) - int(input_tokens or 0))
        else:
            output_tokens = int(output_tokens or 0) + int(thoughts or 0)
    if not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        raise RuntimeError("Phản hồi AI thiếu số token tính phí.")
    return input_tokens, output_tokens


def _tool_output(value: dict[str, Any]) -> str:
    result = json.dumps(value, ensure_ascii=False)
    if len(result) > 30000:
        raise RuntimeError("Ket qua cong cu vuot gioi han 30 KB.")
    return result


def _run_provider_with_tools(
    provider: str, key: str, model: str, task_prompt: str | None = None
) -> tuple[str, float]:
    """Run a normal turn or a focused tool-enabled agent task."""
    history = _conversation(provider)
    if task_prompt:
        if provider == "openai":
            history.append({"role": "user", "content": task_prompt})
        elif provider == "gemini":
            history.append({"role": "user", "parts": [{"text": task_prompt}]})
        else:
            raise ValueError("Nhà cung cấp AI không được hỗ trợ.")
    total_cost = 0.0
    calls_used = 0
    for _ in range(MAX_GITHUB_TOOL_ROUNDS):
        if provider == "openai":
            payload = {"model": model, "input": history, "max_output_tokens": MAX_OUTPUT_TOKENS,
                       "tools": _openai_tool_config(), "tool_choice": "auto"}
            url = "https://api.openai.com/v1/responses"
            headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        else:
            payload = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                       "contents": history,
                       "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
                       "tools": _gemini_tool_config()}
            url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent"
            headers = {"x-goog-api-key": key, "Content-Type": "application/json"}

        request_bytes = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        reservation = budget.reserve_call(provider, model, request_bytes + 256, MAX_OUTPUT_TOKENS)
        budget.mark_submitted(reservation)
        try:
            data, _ = _post_json(url, headers, payload)
            in_tokens, out_tokens = _provider_usage(provider, data)
            total_cost += budget.settle_call(reservation, in_tokens, out_tokens)
        except ProviderHTTPError as exc:
            if exc.status in (400, 401, 403, 404, 413, 422, 429):
                try:
                    budget.release_rejected_call(reservation, exc.status)
                except Exception:
                    try: budget.mark_unknown(reservation)
                    except Exception: pass
            else:
                try: budget.mark_unknown(reservation)
                except Exception: pass
            raise RuntimeError(f"{provider.upper()} bị từ chối yêu cầu: {exc}") from exc
        except Exception as exc:
            try: budget.mark_unknown(reservation)
            except Exception: pass
            raise RuntimeError(str(exc)) from exc

        if provider == "openai":
            output = data.get("output") or []
            calls = [item for item in output if isinstance(item, dict) and item.get("type") == "function_call"]
            if not calls:
                answer = str(data.get("output_text", "")).strip()
                if not answer:
                    answer = "\n".join(
                        str(part.get("text", "")) for item in output if isinstance(item, dict)
                        for part in item.get("content", [])
                        if isinstance(part, dict) and part.get("type") == "output_text"
                    ).strip()
                if not answer: raise RuntimeError("ChatGPT không trả về nội dung văn bản.")
                return answer, total_cost
            # Preserve reasoning and every output item required by Responses continuation.
            history.extend(output)
            for call in calls:
                calls_used += 1
                if calls_used > MAX_GITHUB_TOOL_CALLS:
                    raise RuntimeError("AI vượt giới hạn số lần gọi công cụ GitHub.")
                try:
                    args = json.loads(call.get("arguments", "{}"))
                    result = _execute_github_tool(call.get("name", ""), args)
                except Exception as exc:
                    result = {"error": str(exc)[:1000]}
                history.append({"type": "function_call_output",
                                "call_id": call.get("call_id", ""),
                                "output": _tool_output(result)})
        else:
            candidates = data.get("candidates") or []
            content = candidates[0].get("content", {}) if candidates else {}
            parts = content.get("parts", []) if isinstance(content, dict) else []
            calls = [part["functionCall"] for part in parts
                     if isinstance(part, dict) and isinstance(part.get("functionCall"), dict)]
            if not calls:
                answer = "\n".join(str(part.get("text", "")) for part in parts
                                    if isinstance(part, dict) and part.get("text")).strip()
                if not answer: raise RuntimeError("Gemini không trả về nội dung văn bản.")
                return answer, total_cost
            history.append(content)
            responses = []
            for call in calls:
                calls_used += 1
                if calls_used > MAX_GITHUB_TOOL_CALLS:
                    raise RuntimeError("AI vượt giới hạn số lần gọi công cụ GitHub.")
                try:
                    result = _execute_github_tool(call.get("name", ""), call.get("args", {}))
                except Exception as exc:
                    result = {"error": str(exc)[:1000]}
                function_response = {"name": call.get("name", ""), "response": result}
                if call.get("id") is not None:
                    function_response["id"] = call["id"]
                responses.append({"functionResponse": function_response})
            history.append({"role": "user", "parts": responses})
    raise RuntimeError("AI đã chạm giới hạn vòng gọi công cụ; chưa có câu trả lời cuối.")


def ask_provider(provider: str) -> tuple[str, float]:
    """Call the selected AI with budgeted, allowlisted GitHub tools."""
    keys = secrets_store.load_keys()
    key = keys.get(provider, "")
    if not key:
        raise RuntimeError(
            "Chưa cấu hình khóa " + provider.upper()
            + ". Thoát phòng rồi chạy: python setup_keys.py"
        )
    if provider == "openai":
        model = OPENAI_MODEL
    elif provider == "gemini":
        model = GEMINI_MODEL
    else:
        raise ValueError("Nhà cung cấp AI không được hỗ trợ.")
    return _run_provider_with_tools(provider, key, model)



def ask_provider_task(provider: str, task_prompt: str) -> tuple[str, float]:
    """Run a bounded GitHub-tool agent task using server-side credentials."""
    if provider not in ("openai", "gemini"):
        raise ValueError("Nhà cung cấp AI không được hỗ trợ.")
    if not isinstance(task_prompt, str) or not task_prompt.strip() or len(task_prompt) > 12000:
        raise ValueError("Nhiệm vụ agent rỗng hoặc vượt giới hạn 12 KB.")
    keys = secrets_store.load_keys()
    key = keys.get(provider, "")
    if not key:
        raise RuntimeError("Chưa cấu hình khóa " + provider.upper() + ".")
    model = OPENAI_MODEL if provider == "openai" else GEMINI_MODEL
    return _run_provider_with_tools(provider, key, model, task_prompt=task_prompt)


def ask_chatgpt() -> tuple[str, float]:
    """Gọi riêng ChatGPT bằng cấu hình và ngân sách OpenAI."""
    return ask_provider("openai")


def ask_gemini() -> tuple[str, float]:
    """Gọi riêng Gemini bằng cấu hình và ngân sách Google."""
    return ask_provider("gemini")


def _ask_direct_text(provider: str, system_text: str, user_text: str) -> tuple[str, float]:
    """Send a focused debate turn with the same reservation/settlement safeguards."""
    keys = secrets_store.load_keys()
    key = keys.get(provider, "")
    if not key:
        raise RuntimeError("Chưa cấu hình khóa " + provider.upper() + ".")
    if provider == "openai":
        model = OPENAI_MODEL
        payload = {
            "model": model,
            "input": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": user_text},
            ],
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        }
        url = "https://api.openai.com/v1/responses"
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    elif provider == "gemini":
        model = GEMINI_MODEL
        payload = {
            "systemInstruction": {"parts": [{"text": system_text}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + model + ":generateContent"
        )
        headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    else:
        raise ValueError("Nhà cung cấp AI không được hỗ trợ.")

    request_bytes = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    reservation = budget.reserve_call(
        provider, model, request_bytes + 256, MAX_OUTPUT_TOKENS
    )
    budget.mark_submitted(reservation)
    try:
        data, _ = _post_json(url, headers, payload)
        if provider == "openai":
            answer, input_tokens, output_tokens = _extract_openai(data)
        else:
            answer, input_tokens, output_tokens = _extract_gemini(data)
        cost = budget.settle_call(reservation, input_tokens, output_tokens)
        return answer, cost
    except ProviderHTTPError as exc:
        if exc.status in (400, 401, 403, 404, 413, 422, 429):
            try:
                budget.release_rejected_call(reservation, exc.status)
            except Exception:
                try:
                    budget.mark_unknown(reservation)
                except Exception:
                    pass
        else:
            try:
                budget.mark_unknown(reservation)
            except Exception:
                pass
        raise RuntimeError(f"{provider.upper()} bị từ chối yêu cầu: {exc}") from exc
    except Exception:
        try:
            budget.mark_unknown(reservation)
        except Exception:
            pass
        raise


def _gemini_agrees(review: str) -> bool:
    """Only an explicit leading agreement marker ends the review loop."""
    first_line = str(review).strip().splitlines()[0].strip().upper() if str(review).strip() else ""
    return first_line.startswith("[ĐỒNG Ý]")


def _extract_file_blocks(answer: str) -> tuple[str, list[tuple[str, str]]]:
    pattern = re.compile(r"<<FILE:\s*([^>\r\n]+)>>\s*\n(.*?)\n\s*<<END FILE>>", re.DOTALL | re.IGNORECASE)
    files = []
    for match in pattern.finditer(str(answer)):
        name = Path(match.group(1).strip()).name
        body = match.group(2)
        allowed_extensions = {".txt", ".md", ".py", ".js", ".ts", ".json", ".csv", ".html", ".css", ".xml", ".yaml", ".yml", ".sh", ".lua", ".sql", ".toml", ".ini", ".java", ".kt", ".c", ".cpp", ".h", ".go", ".rs", ".swift", ".rb", ".php", ".jsx", ".tsx"}
        if name and name not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", name) and len(body.encode("utf-8")) <= 1_000_000 and Path(name).suffix.lower() in allowed_extensions:
            files.append((name, body))
    return pattern.sub("", str(answer)).strip(), files


def _save_generated_files(answer: str, creator: str) -> str:
    """Save validated AI file blocks to Android Downloads or private exports."""
    visible, files = _extract_file_blocks(answer)
    if not files:
        return visible
    downloads = Path.home() / "storage" / "downloads"
    target_dir = downloads / "AI-Room" if downloads.exists() and downloads.is_dir() else Path(__file__).resolve().parent / "exports"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        target_dir = Path(__file__).resolve().parent / "exports"
        target_dir.mkdir(parents=True, exist_ok=True)
    for name, body in files:
        target = target_dir / name
        stem, ext = os.path.splitext(name)
        suffix = 1
        while target.exists():
            target = target_dir / f"{stem}_{suffix}{ext}"
            suffix += 1
            if suffix > 1000:
                raise RuntimeError("Không tạo được tên file duy nhất.")
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            target.unlink(missing_ok=True)
            raise
        add_message("FILE_OUT", f"{target.name}\nĐã lưu trên điện thoại: {target}")
    return visible


def _review_one_answer(reviewer: str, author: str, prompt: str, answer: str) -> str:
    review_prompt = (
        f"YÊU CẦU GỐC:\n{prompt}\n\nCÂU TRẢ LỜI CỦA {author}:\n{answer}\n\n"
        "Kiểm tra độc lập tính đúng, đủ và an toàn. Nếu đúng, dòng đầu là [ĐỒNG Ý]. "
        "Nếu sai/thiếu, dòng đầu là [CẦN SỬA], nêu rõ lỗi và cách sửa. Không bịa lỗi."
    )
    system = f"Bạn là {reviewer}, người kiểm tra độc lập. Không mặc định AI kia đúng."
    text, _ = _ask_direct_text("openai" if reviewer == "GPT" else "gemini", system, review_prompt)
    return text


def _review_and_revise(
    reviewer: str, author: str, prompt: str, answer: str, max_rounds: int = 3
) -> str:
    """Review and revise repeatedly, stopping on agreement, shutdown, or safe cap."""
    current_answer = answer
    last_review = ""
    for round_number in range(1, max_rounds + 1):
        if stop_event.is_set() or debate_interrupt.is_set():
            return current_answer
        review = _review_one_answer(reviewer, author, prompt, current_answer)
        if stop_event.is_set() or debate_interrupt.is_set():
            return current_answer
        if _gemini_agrees(review):
            return current_answer
        last_review = review
        add_message(
            reviewer,
            f"Phản biện câu trả lời của {author} (vòng {round_number}/{max_rounds}):\n{review}",
        )
        if stop_event.is_set() or debate_interrupt.is_set():
            return current_answer
        revised_raw, _ = _ask_direct_text(
            "openai" if author == "GPT" else "gemini",
            SYSTEM_PROMPT,
            f"YÊU CẦU:\n{prompt}\n\nBẢN CỦA BẠN:\n{current_answer}\n\n"
            f"PHẢN BIỆN VÒNG {round_number}:\n{review}\n\n"
            "Tự kiểm chứng từng ý phản biện, chỉ sửa điểm sai có căn cứ, "
            "giữ lại phần đúng và trả bản hoàn chỉnh. "
            "Nếu xuất tệp, dùng <<FILE: ten.ext>> ... <<END FILE>>.",
        )
        revised_visible = _save_generated_files(revised_raw, author)
        add_message(author, revised_visible or "(Đã cập nhật tệp ở mục bên dưới.)")
        current_answer = revised_raw

    if stop_event.is_set() or debate_interrupt.is_set():
        return current_answer
    final_review = _review_one_answer(reviewer, author, prompt, current_answer)
    if stop_event.is_set() or debate_interrupt.is_set():
        return current_answer
    if not _gemini_agrees(final_review):
        add_message(
            reviewer,
            f"Vẫn còn điểm chưa thống nhất về câu trả lời của {author} "
            f"sau {max_rounds} vòng sửa:\n{final_review or last_review}",
        )
    return current_answer


def _is_repository_task(prompt: str) -> bool:
    """Enable write-capable collaboration only for explicit repository/code work."""
    value = str(prompt).casefold()
    markers = (
        "github", "repository", "mã nguồn", "coding", "sửa lỗi", "fix lỗi",
        "kiểm tra code", "rà soát code", "commit", "pull request", "branch", "nhánh",
    )
    if any(marker in value for marker in markers):
        return True
    return bool(re.search(r"(?<![a-z0-9_])(?:repo|code)(?![a-z0-9_])", value))


def _agent_task(provider: str, instruction: str) -> str:
    """Run one bounded tool-enabled task; tool bridge validates every write."""
    answer, _cost = ask_provider_task(provider, instruction)
    return answer.strip()


def _collaborative_code_review(
    prompt: str, gpt_answer: str, gemini_answer: str, max_rounds: int = 2
) -> None:
    """Run bounded reviewer/author cycles; every repair receives an independent re-check."""
    if not isinstance(max_rounds, int) or isinstance(max_rounds, bool) or not 1 <= max_rounds <= 2:
        raise ValueError("Số vòng sửa mã phải từ 1 đến 2.")

    roles = (
        ("gemini", "GEMINI", "openai", "GPT", gpt_answer),
        ("openai", "GPT", "gemini", "GEMINI", gemini_answer),
    )
    for reviewer_provider, reviewer_name, author_provider, author_name, draft in roles:
        current_report = draft
        for round_number in range(1, max_rounds + 1):
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            review = _agent_task(
                reviewer_provider,
                "Bạn là người rà soát độc lập, KHÔNG sửa hoặc commit ở bước này. "
                "Dùng github_list_files/github_read_file để kiểm tra repository thực tế. "
                "Trả dòng đầu [ĐỒNG Ý] nếu không có lỗi đáng kể; hoặc [CẦN SỬA] "
                "kèm đường dẫn, vị trí, bằng chứng và nguyên nhân. Không suy đoán.\n\n"
                f"VÒNG {round_number}/{max_rounds}\nYÊU CẦU GỐC:\n{prompt}\n\n"
                f"BẢN/THAY ĐỔI CẦN RÀ SOÁT:\n{current_report}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(reviewer_name, f"Rà soát mã nguồn {author_name} (vòng {round_number}):\n{review}")
            if review.lstrip().startswith("[ĐỒNG Ý]"):
                break
            if not review.lstrip().startswith("[CẦN SỬA]"):
                add_message("SYSTEM", "Dừng vòng rà soát: AI rà soát không trả đúng định dạng kết luận.")
                break

            verified = _agent_task(
                author_provider,
                "Xác minh phản biện bằng cách đọc file thật qua GitHub tools. Chưa được sửa/commit. "
                "Trả [XÁC NHẬN LỖI] nếu reviewer đúng, hoặc [PHẢN ĐỐI] kèm bằng chứng nếu sai.\n\n"
                f"YÊU CẦU:\n{prompt}\n\nBẢN CẦN KIỂM TRA:\n{current_report}\n\nPHẢN BIỆN:\n{review}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(author_name, f"Xác minh phản biện: \n{verified}")
            if verified.lstrip().startswith("[PHẢN ĐỐI]"):
                break
            if not verified.lstrip().startswith("[XÁC NHẬN LỖI]"):
                add_message("SYSTEM", "Dừng vòng sửa: chưa xác minh được lỗi bằng bằng chứng.")
                break

            patch_result = _agent_task(
                reviewer_provider,
                "Lỗi đã được tác giả xác nhận. Bạn được trực tiếp sửa repository bằng GitHub tools. "
                "Đọc lại file mới nhất, chỉ sửa lỗi đã xác nhận. Bridge phải chạy compile và toàn bộ "
                "unittest trước commit. Nếu thất bại thì không commit; chỉ báo SHA khi tool trả thành công.\n\n"
                f"YÊU CẦU:\n{prompt}\n\nPHẢN BIỆN:\n{review}\n\nXÁC NHẬN:\n{verified}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(reviewer_name, f"Kết quả sửa trực tiếp: \n{patch_result}")

            final_check = _agent_task(
                author_provider,
                "Đọc trạng thái mới nhất bằng GitHub tools và kiểm tra patch/commit thực tế. "
                "Trả [ĐÃ XÁC MINH] nếu đúng; [CẦN SỬA] kèm bằng chứng nếu còn lỗi; "
                "[CHƯA XÁC MINH] nếu thiếu dữ liệu. Không tự nhận test đã chạy nếu không có bằng chứng.\n\n"
                f"YÊU CẦU:\n{prompt}\n\nBÁO CÁO SỬA:\n{patch_result}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(author_name, f"Kiểm tra sau sửa: \n{final_check}")
            if final_check.lstrip().startswith("[ĐÃ XÁC MINH]"):
                break
            if not final_check.lstrip().startswith("[CẦN SỬA]"):
                add_message("SYSTEM", "Patch chưa được xác minh; giữ nguyên trạng thái và không tuyên bố hoàn tất.")
                break

            confirm = _agent_task(
                reviewer_provider,
                "Xác minh độc lập lỗi còn lại bằng cách đọc trạng thái mới nhất. "
                "Trả [XÁC NHẬN LỖI] kèm bằng chứng hoặc [PHẢN ĐỐI]. Chưa sửa ở bước này.\n\n"
                + final_check
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(reviewer_name, f"Xác minh lỗi sau sửa: \n{confirm}")
            if not confirm.lstrip().startswith("[XÁC NHẬN LỖI]"):
                break

            repair = _agent_task(
                author_provider,
                "Reviewer đã xác nhận lỗi còn lại. Bạn được trực tiếp sửa lỗi bằng GitHub tools. "
                "Đọc file mới nhất, sửa tối thiểu, để Bridge chạy compile + toàn bộ unittest. "
                "Không báo thành công nếu tool không trả SHA commit.\n\n"
                f"YÊU CẦU:\n{prompt}\n\nLỖI ĐÃ XÁC NHẬN:\n{final_check}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(author_name, f"Vòng sửa bổ sung: \n{repair}")

            # Independent final re-check after the author-side repair.
            recheck = _agent_task(
                reviewer_provider,
                "Kiểm tra lại trạng thái mới nhất bằng GitHub tools sau bản sửa bổ sung. "
                "Trả [ĐÃ XÁC MINH] nếu hết lỗi và có bằng chứng commit/test; "
                "[CẦN SỬA] nếu còn lỗi có bằng chứng; [CHƯA XÁC MINH] nếu thiếu dữ liệu. "
                "Không tự suy diễn.\n\n"
                f"YÊU CẦU:\n{prompt}\n\nBÁO CÁO SỬA:\n{repair}"
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            add_message(reviewer_name, f"Kiểm tra độc lập sau sửa bổ sung: \n{recheck}")
            if recheck.lstrip().startswith("[CẦN SỬA]") and round_number < max_rounds:
                current_report = recheck
                continue
            if not recheck.lstrip().startswith("[ĐÃ XÁC MINH]"):
                add_message("SYSTEM", "Hết vòng kiểm tra an toàn; kết quả vẫn chưa được xác minh hoàn toàn.")
            break

def _ask_group_provider(ask_cloud, provider: str, sender: str) -> tuple[str | None, bool]:
    """Prefer cloud inference, then use the matching local persona when offline."""
    try:
        answer, _ = ask_cloud()
        return answer, True
    except Exception:
        if stop_event.is_set():
            return None, False
        try:
            answer, _elapsed = offline_ai.ask(provider)
            return answer, False
        except Exception:
            # Keep provider diagnostics private; the visible reply uses only its name.
            return None, False


def run_group_turn(prompt: str, max_rounds: int = 1) -> None:
    """Both AIs answer independently, then cross-check until agreement or the safe cap."""
    if not isinstance(max_rounds, int) or not 1 <= max_rounds <= 3:
        raise ValueError("Số vòng phản biện phải từ 1 đến 3 để giới hạn chi phí API.")
    if stop_event.is_set():
        return

    # Call GPT first, then check shutdown before starting Gemini. This makes
    # exit/interruption deterministic and still avoids local inference unless needed.
    results: dict[str, tuple[str | None, bool]] = {}
    for ask_cloud, provider, sender in (
        (ask_chatgpt, "openai", "GPT"),
        (ask_gemini, "gemini", "GEMINI"),
    ):
        if stop_event.is_set():
            break
        try:
            raw, cloud = _ask_group_provider(ask_cloud, provider, sender)
        except Exception:
            raw, cloud = None, False
        results[sender] = (raw, cloud)
        if raw is not None:
            visible = _save_generated_files(raw, sender)
            output_sender = sender if cloud else sender + "_LOCAL"
            add_message(
                output_sender,
                visible or f"({display_name(output_sender)} đã xuất tệp ở mục bên dưới.)"
            )
        else:
            add_message(
                "SYSTEM",
                f"{display_name(sender)} chưa trả lời được. Kiểm tra kết nối mạng, API key và máy chủ AI cục bộ."
            )

    if stop_event.is_set():
        return
    gpt_raw, gpt_cloud = results.get("GPT", (None, False))
    gemini_raw, gemini_cloud = results.get("GEMINI", (None, False))
    if gpt_raw is None or gemini_raw is None:
        add_message("SYSTEM", "Bỏ qua phản biện chéo vì chưa có đủ hai câu trả lời.")
        return
    if not gpt_cloud or not gemini_cloud:
        add_message(
            "SYSTEM",
            "Bỏ qua phản biện chéo vì có ít nhất một AI đang chạy bằng mô hình cục bộ."
        )
        return

    # Repository edits use a stricter tool-enabled handoff; ordinary chat keeps
    # the bounded text review flow. New user messages interrupt either workflow.
    if stop_event.is_set() or debate_interrupt.is_set():
        return
    debate_active.set()
    try:
        if _is_repository_task(prompt):
            _collaborative_code_review(
                prompt, gpt_raw, gemini_raw, max_rounds=min(max_rounds, 2)
            )
        else:
            _review_and_revise(
                reviewer="GEMINI", author="GPT", prompt=prompt,
                answer=gpt_raw, max_rounds=max_rounds,
            )
            if stop_event.is_set() or debate_interrupt.is_set():
                return
            _review_and_revise(
                reviewer="GPT", author="GEMINI", prompt=prompt,
                answer=gemini_raw, max_rounds=max_rounds,
            )
    finally:
        debate_active.clear()
        debate_interrupt.clear()


def _ask_agent_with_fallback(ask_ai, provider: str, sender: str) -> None:
    """Use the cloud provider when configured; otherwise fall back to loopback AI."""
    try:
        answer, cost = ask_ai()
        add_message(sender, answer)
        add_message(
            "SYSTEM",
            f"Chi phí ghi nhận {display_name(sender)}: {cost:,.4f}đ."
        )
        return
    except Exception:
        # Do not echo provider errors: they may contain request metadata.
        pass

    try:
        answer, elapsed = offline_ai.ask(provider)
        add_message(sender + "_LOCAL", answer)
        add_message(
            "SYSTEM",
            f"{display_name(sender)} đang trả lời bằng mô hình AI cục bộ "
            f"(offline/local, không tính phí API; {elapsed:.1f}s). "
            "Đây không phải phản hồi từ dịch vụ ChatGPT/Gemini trên đám mây."
        )
    except Exception as local_error:
        add_message(
            "SYSTEM",
            f"{display_name(sender)} chưa trả lời được. "
            "Cần API key online hợp lệ hoặc máy chủ AI cục bộ đang chạy. "
            f"Chi tiết offline: {str(local_error)[:220]}"
        )


def _ai_worker() -> None:
    while True:
        prompt = task_queue.get()
        try:
            if prompt is None:
                return
            if stop_event.is_set():
                continue
            try:
                # Always use parallel cloud providers. Never fall back to slow
                # phone-local inference in this chat mode.
                run_group_turn(prompt)
            except Exception:
                add_message(
                    "GPT",
                    "Quy trình trả lời gặp lỗi. Kiểm tra /status và /budget."
                )
        finally:
            task_queue.task_done()


def save_text_file(arguments: str) -> str:
    """Export chat or AI answers to a private local TXT file."""
    parts = arguments.strip().split(maxsplit=1)
    selection = parts[0].lower() if parts else "all"
    raw_name = parts[1].strip() if len(parts) > 1 else ""
    if selection not in ("all", "gpt", "gemini", "both"):
        raise ValueError("Cú pháp: /save [all|gpt|gemini|both] [ten_file]")

    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_name).strip("_-")
    stem = (stem[:48] if stem else "room_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    export_dir = Path(__file__).resolve().parent / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    if export_dir.is_symlink() or not export_dir.is_dir():
        raise RuntimeError("Thư mục exports không an toàn.")

    history = storage.get_history()
    allowed = {
        "all": {"YOU", "GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL", "SYSTEM"},
        "gpt": {"GPT", "GPT_LOCAL"},
        "gemini": {"GEMINI", "GEMINI_LOCAL"},
        "both": {"GPT", "GEMINI", "GPT_LOCAL", "GEMINI_LOCAL"},
    }[selection]
    lines = []
    for item in history:
        sender = str(item.get("sender", "SYSTEM")).upper()
        if sender not in allowed:
            continue
        timestamp = format_timestamp(item.get("created_at"))
        if sender == "SYSTEM":
            lines.append(f"[{timestamp}] •")
        else:
            lines.append(f"[{timestamp}] {display_name(sender)}:")
        lines.append(unicodedata.normalize("NFC", str(item.get("content", ""))))
        lines.append("")

    if not lines:
        raise RuntimeError("Chưa có nội dung phù hợp để xuất TXT.")

    body = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
    target = export_dir / (stem + ".txt")
    suffix = 1
    while True:
        try:
            fd = os.open(
                str(target),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            break
        except FileExistsError:
            target = export_dir / f"{stem}_{suffix}.txt"
            suffix += 1
            if suffix > 1000:
                raise RuntimeError("Không tạo được tên file TXT duy nhất.")

    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return f"Đã lưu {len(lines) // 3} mục vào: {target}"


def _validate_office_archive(archive: zipfile.ZipFile) -> set[str]:
    """Reject oversized or ambiguous Office archives before reading XML data."""
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise RuntimeError("Tệp Office có quá nhiều thành phần nén.")
    names = [info.filename for info in infos]
    if len(set(names)) != len(names):
        raise RuntimeError("Tệp Office có tên thành phần bị trùng.")
    total_unpacked = 0
    for info in infos:
        if info.file_size < 0 or info.compress_size < 0:
            raise RuntimeError("Tệp Office có kích thước thành phần không hợp lệ.")
        total_unpacked += info.file_size
        if total_unpacked > MAX_ARCHIVE_UNPACKED_BYTES:
            raise RuntimeError("Tệp Office giải nén vượt giới hạn an toàn 50 MB.")
        is_xml_payload = (
            info.filename in ("word/document.xml", "xl/sharedStrings.xml")
            or (
                info.filename.startswith("xl/worksheets/sheet")
                and info.filename.endswith(".xml")
            )
        )
        if is_xml_payload and info.file_size > MAX_OFFICE_XML_MEMBER_BYTES:
            raise RuntimeError("Thành phần XML Office vượt giới hạn an toàn 12 MB.")
    return set(names)


def _read_office_member(archive: zipfile.ZipFile, name: str) -> bytes:
    """Read one Office XML member with a hard decompressed-byte limit."""
    info = archive.getinfo(name)
    if info.file_size > MAX_OFFICE_XML_MEMBER_BYTES:
        raise RuntimeError("Thành phần XML Office vượt giới hạn an toàn 12 MB.")
    with archive.open(name, "r") as stream:
        raw = stream.read(MAX_OFFICE_XML_MEMBER_BYTES + 1)
    if len(raw) > MAX_OFFICE_XML_MEMBER_BYTES:
        raise RuntimeError("Thành phần XML Office vượt giới hạn an toàn 12 MB.")
    return raw


def _detect_upload_type(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"%PDF-"):
        return "pdf", ".pdf"
    if raw.startswith(b"PK\x03\x04"):
        try:
            import io
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = _validate_office_archive(archive)
            if "word/document.xml" in names:
                return "docx", ".docx"
            if "xl/workbook.xml" in names:
                return "xlsx", ".xlsx"
        except Exception:
            pass
        return "zip", ".zip"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image", ".jpg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image", ".gif"
    try:
        raw.decode("utf-8-sig")
        return "text", ".txt"
    except UnicodeDecodeError:
        return "binary", ".bin"


def _extract_upload_text(path: Path, kind: str) -> str:
    raw = path.read_bytes()
    if kind == "text":
        return raw.decode("utf-8-sig")[:12000]
    if kind == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF cần cài pypdf bằng: pip install pypdf") from exc
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:30])[:12000]
    if kind in ("docx", "xlsx"):
        import io
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = _validate_office_archive(archive)
            if kind == "docx":
                root = ET.fromstring(_read_office_member(archive, "word/document.xml"))
                return "\n".join("".join(p.itertext()) for p in root.iter() if p.tag.endswith("}p"))[:12000]
            shared = []
            if "xl/sharedStrings.xml" in names:
                root = ET.fromstring(_read_office_member(archive, "xl/sharedStrings.xml"))
                shared = ["".join(item.itertext()) for item in root]
            rows = []
            sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            for sheet in sheets[:10]:
                root = ET.fromstring(_read_office_member(archive, sheet))
                for row in root.iter():
                    if not row.tag.endswith("}row"):
                        continue
                    values = []
                    for cell in row:
                        if not cell.tag.endswith("}c"):
                            continue
                        value = next((node for node in cell if node.tag.endswith("}v")), None)
                        inline = next((node for node in cell if node.tag.endswith("}is")), None)
                        item = (value.text or "") if value is not None else ""
                        if value is not None and cell.attrib.get("t") == "s":
                            try:
                                item = shared[int(item)]
                            except (ValueError, IndexError):
                                pass
                        elif inline is not None:
                            item = "".join(inline.itertext())
                        values.append(item)
                    rows.append("\t".join(values))
                    if len(rows) >= 300:
                        break
            return "\n".join(rows)[:12000]
    if kind == "image":
        return "Đã đính kèm ảnh, nhưng AI Room bản hiện tại chưa có OCR/thị giác để đọc nội dung ảnh."
    return "Tệp nhị phân chưa hỗ trợ trích xuất nội dung."


def pick_and_attach_file() -> None:
    picker = shutil.which("termux-storage-get")
    if not picker:
        add_message("SYSTEM", "Chưa có termux-storage-get. Cần ứng dụng Termux:API và gói termux-api.")
        return
    incoming = Path(__file__).resolve().parent / "data" / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    target = incoming / "selected_upload.bin"
    try:
        target.unlink(missing_ok=True)
        result = subprocess.run(
            [picker, str(target)], timeout=180, check=False,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        if result.returncode != 0 or not target.is_file():
            add_message("SYSTEM", "Chưa nhận được file (có thể đã hủy chọn).")
            return
        if target.stat().st_size > 4_000_000:
            raise RuntimeError("File vượt giới hạn 4 MB.")
        kind, ext = _detect_upload_type(target.read_bytes())
        if kind in ("image", "binary", "zip"):
            raise RuntimeError("Định dạng này chưa được hỗ trợ đọc. Hiện hỗ trợ văn bản, PDF, DOCX và XLSX.")
        name = "tep_dinh_kem" + ext
        extracted = _extract_upload_text(target, kind)
        content = (
            f"Tên file: {name}\nLoại: {kind}\n"
            f"Nội dung trích xuất (giới hạn 12.000 ký tự):\n{extracted or '(Không có văn bản trích xuất được.)'}"
        )
        add_message("FILE", content)
        add_message("SYSTEM", "Đã đính kèm file vào ngữ cảnh. Gửi yêu cầu tiếp theo để ChatGPT và Gemini cùng đọc.")
    except Exception as exc:
        add_message("SYSTEM", "Không đọc được file: " + str(exc)[:240])
    finally:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass


def show_history_console() -> None:
    history = storage.get_history(limit=12)
    print("\n========== LỊCH SỬ AI ROOM ==========")
    print(f"Tổng tin nhắn đã lưu: {storage.count_messages()}")
    if not history:
        print("Chưa có lịch sử.")
        return
    for item in history:
        sender = str(item.get("sender", "SYSTEM")).upper()
        content = str(item.get("content", "")).replace("\n", " ")
        if sender == "FILE":
            content = content.split("Nội dung trích xuất", 1)[0].strip()
        print(f"[{format_timestamp(item.get('created_at'))}] {display_name(sender)}: {content[:160]}")


def control_menu() -> None:
    while True:
        print("\n╔══════════════════════════════════╗")
        print("║       NHÓM 2 THẰNG TAY SAI       ║")
        print("╚══════════════════════════════════╝")
        print("1. Vào phòng chat")
        print("2. Xem lịch sử (/lichsu)")
        print("3. Xuất lịch sử TXT (/save)")
        print("4. Xem ngân sách (/budget)")
        print("5. Kiểm tra trạng thái AI")
        print("0. Thoát")
        choice = input("Chọn chức năng: ").strip()
        if choice == "1":
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--chat"], check=False)
        elif choice == "2":
            show_history_console()
        elif choice == "3":
            try:
                print(save_text_file("all"))
            except Exception as exc:
                print("Không xuất được:", exc)
        elif choice == "4":
            ensure_budget_configuration()
            print(_budget_summary())
        elif choice == "5":
            print(_status_text())
        elif choice == "0":
            return
        else:
            print("Chọn số từ 0 đến 5.")


def install_shell_commands() -> None:
    # Bind commands to the exact room.py being executed. Never assume the
    # project lives directly at ~/kaitun-draco-room: users may run it from
    # ~/kaitun-draco-repo/kaitun-draco-room or another checkout.
    script_path = Path(__file__).resolve()
    quoted_script = "'" + str(script_path).replace("'", "'\\''") + "'"
    block = (
        "# >>> KAITUN DRACO AI ROOM COMMANDS >>>\n"
        f'/menu() {{ python {quoted_script} --menu; }}\n'
        f'/chat() {{ python {quoted_script} --chat; }}\n'
        f'/lichsu() {{ python {quoted_script} --history; }}\n'
        "# <<< KAITUN DRACO AI ROOM COMMANDS <<<"
    )
    start_marker = "# >>> KAITUN DRACO AI ROOM COMMANDS >>>"
    end_marker = "# <<< KAITUN DRACO AI ROOM COMMANDS <<<"
    for filename in (".bashrc", ".bash_profile"):
        target = Path.home() / filename
        existing = target.read_text(encoding="utf-8") if target.exists() else ""
        start = existing.find(start_marker)
        if start >= 0:
            end = existing.find(end_marker, start)
            if end < 0:
                raise RuntimeError(
                    f"Khối lệnh trong {filename} bị thiếu dấu kết thúc; "
                    "không sửa để tránh làm hỏng cấu hình shell."
                )
            end += len(end_marker)
            updated = existing[:start] + block + existing[end:]
            if updated == existing:
                print("Lệnh đã trỏ đúng file trong", filename)
                continue
            backup = target.with_name(
                target.name + ".backup-" + datetime.now().strftime("%Y%m%d-%H%M%S")
            )
            shutil.copy2(target, backup)
            target.write_text(updated, encoding="utf-8")
            print("Đã sửa đường dẫn lệnh trong", filename, "(đã sao lưu:", backup, ")")
            continue
        if target.exists():
            backup = target.with_name(
                target.name + ".backup-" + datetime.now().strftime("%Y%m%d-%H%M%S")
            )
            shutil.copy2(target, backup)
            print("Sao lưu:", backup)
        prefix = block + "\n\n"
        target.write_text(prefix + existing.lstrip(), encoding="utf-8")
        print("Đã thêm lệnh vào", target)
    print("Đã cài /menu, /chat và /lichsu theo đúng vị trí room.py đang chạy. Mở lại Termux hoặc nạp lại shell config.")


def _remove_latest_ai_reply(provider: str) -> None:
    senders = ("GPT", "GPT_LOCAL") if provider == "gpt" else ("GEMINI", "GEMINI_LOCAL")
    removed = storage.delete_latest_message(senders)
    load_history()
    if app is not None:
        try:
            app.invalidate()
        except Exception:
            pass
    name = "ChatGPT" if provider == "gpt" else "Gemini"
    add_message(
        "SYSTEM",
        f"Đã xóa câu trả lời {name} mới nhất." if removed
        else f"Chưa có câu trả lời {name} nào để xóa."
    )


def _clear_all_chat_messages() -> None:
    removed = storage.clear_history()
    with messages_lock:
        messages.clear()
    if app is not None:
        try:
            app.invalidate()
        except Exception:
            pass
    # Keep the transcript truly empty; do not append a confirmation row.


def _open_vietnamese_dialog() -> None:
    """Use Android's native text dialog so Gboard can compose Vietnamese accents."""
    if chat_box is None:
        add_message("SYSTEM", "Ô nhập tin nhắn chưa sẵn sàng.")
        return
    try:
        result = subprocess.run(
            ["termux-dialog", "text", "-t", "Nhập tin nhắn tiếng Việt"],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except FileNotFoundError:
        add_message(
            "SYSTEM",
            "Thiếu termux-dialog. Cài Termux:API và ứng dụng Termux:API, "
            "sau đó mở lại Termux."
        )
        return
    except subprocess.TimeoutExpired:
        add_message("SYSTEM", "Hộp nhập tiếng Việt đã hết thời gian chờ.")
        return
    if result.returncode != 0 or not result.stdout.strip():
        add_message("SYSTEM", "Không nhận được nội dung từ hộp nhập tiếng Việt.")
        return
    try:
        payload = json.loads(result.stdout)
    except (TypeError, json.JSONDecodeError):
        add_message("SYSTEM", "Termux:API trả dữ liệu không hợp lệ.")
        return
    # Termux:API's text widget commonly returns code=-1 when OK is
    # tapped (unlike confirm/sheet, which may return 0). Some builds return
    # 0, while cancellation/dismissal commonly returns -2 with empty text.
    # Trust a non-empty text payload instead of treating -1 as cancellation.
    text = payload.get("text")
    if isinstance(text, str):
        text = unicodedata.normalize("NFC", text.strip())
    else:
        text = ""
    code = payload.get("code")
    if not text:
        if code in (-2, "-2"):
            add_message("SYSTEM", "Đại ca đã đóng hoặc hủy hộp nhập tiếng Việt; chưa có nội dung nào được gửi.")
        else:
            add_message("SYSTEM", "Hộp nhập tiếng Việt đang để trống.")
        return
    chat_box.text = unicodedata.normalize("NFC", text.strip())
    if app is not None:
        try:
            app.invalidate()
        except Exception:
            pass
    add_message(
        "SYSTEM",
        "Đã đưa nội dung có dấu vào ô chat. Kiểm tra lại rồi nhấn Enter để gửi."
    )


def _export_termux_source_zip() -> None:
    """Export Termux source files while excluding credentials and runtime data."""
    home = Path.home().resolve()
    allowed = {
        ".py", ".pyw", ".sh", ".bash", ".zsh", ".lua", ".luau",
        ".js", ".jsx", ".ts", ".tsx", ".mjs", ".c", ".h", ".cpp",
        ".hpp", ".java", ".kt", ".kts", ".swift", ".rs", ".go",
        ".rb", ".php", ".pl", ".sql", ".xml", ".gradle", ".toml",
        ".yaml", ".yml", ".md", ".txt", ".html", ".css", ".json",
    }
    excluded_dirs = {
        ".git", ".venv", "venv", "node_modules", "__pycache__",
        ".pytest_cache", ".mypy_cache", ".gradle", ".npm", ".cache",
        ".local", "site-packages", "dist-packages", "data", "logs",
        "backups", ".sync-backups", "exports", "incoming",
    }
    secret_words = (
        ".env", "secret", "token", "credential", "password",
        "keystore", "private_key", "id_rsa", "id_ed25519",
        "github_token", "service_account",
    )
    excluded_suffixes = {
        ".db", ".sqlite", ".sqlite3", ".pem", ".p12", ".pfx",
        ".jks", ".keystore", ".key", ".log", ".zip", ".7z", ".rar",
    }
    secret_content_patterns = (
        re.compile(rb"sk-[A-Za-z0-9_-]{20,}"),
        re.compile(rb"AIza[0-9A-Za-z_-]{30,}"),
        re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}"),
        re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(
            rb"(?i)(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)"
            rb"\s*[\"']?\s*[:=]\s*[\"'][^\"']{8,}"
        ),
    )

    downloads = home / "storage" / "downloads"
    if not downloads.is_dir():
        downloads = home / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    target = downloads / ("Termux-Code-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".zip")
    count = 0
    total_bytes = 0
    skipped_large = 0

    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for folder, dirs, files in os.walk(home):
                current = Path(folder)
                dirs[:] = sorted(
                    name for name in dirs
                    if name not in excluded_dirs and not name.startswith(".sync-")
                )
                for filename in sorted(files):
                    source = current / filename
                    lower_name = filename.lower()
                    suffix = source.suffix.lower()
                    if suffix not in allowed or suffix in excluded_suffixes:
                        continue
                    if any(word in lower_name for word in secret_words):
                        continue
                    try:
                        if source.is_symlink() or not source.is_file():
                            continue
                        size = source.stat().st_size
                        if size > 20 * 1024 * 1024 or total_bytes + size > 200 * 1024 * 1024:
                            skipped_large += 1
                            continue
                        raw = source.read_bytes()
                        if any(pattern.search(raw) for pattern in secret_content_patterns):
                            continue
                        archive.writestr(source.relative_to(home).as_posix(), raw)
                        count += 1
                        total_bytes += size
                    except (OSError, ValueError):
                        continue
        if count == 0:
            target.unlink(missing_ok=True)
            add_message("SYSTEM", "Không tìm thấy tệp mã nguồn phù hợp trong Termux.")
            return
        add_message(
            "FILE_OUT",
            f"{target.name}\nĐã xuất {count} tệp mã nguồn ({total_bytes // 1024} KB). "
            f"Đã loại trừ khóa bí mật, dữ liệu chat, log và thư mục phụ thuộc. "
            f"Bỏ qua {skipped_large} tệp quá lớn.\nVị trí: {target}"
        )
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        add_message("SYSTEM", "Không xuất được ZIP mã nguồn: " + str(exc)[:240])


def handle_command(command: str) -> bool:
    value = command.strip().lower()
    if value in ("/exit", "/quit"):
        if app is not None:
            app.exit()
        return True
    if value == "/menu":
        if app is not None:
            app.exit(result="menu")
        return True
    if value == "/chat":
        add_message("SYSTEM", "Đại ca đang ở trong phòng chat rồi.")
        return True
    if value == "/xoagpt":
        _remove_latest_ai_reply("gpt")
        return True
    if value == "/xoagmn":
        _remove_latest_ai_reply("gemini")
        return True
    if value == "/xoaall":
        _clear_all_chat_messages()
        return True
    if value == "/tiengviet":
        _open_vietnamese_dialog()
        return True
    if value == "/filezip":
        _export_termux_source_zip()
        return True
    if value == "/help":
        add_message(
            "SYSTEM",
            "Lệnh: /help, /menu, /chat, /file, /filezip, /lichsu, /input, /tiengviet, /xoagpt, /xoagmn, /xoaall, /budget, /status, /offline, /github, /keys, /count, /history, /setup, /save, /exit. "
            "Có API key thì dùng ChatGPT/Gemini online; khi thiếu key hoặc mất mạng, tự chuyển sang AI cục bộ "
            "nếu llama-server đang chạy. GitHub chỉ thao tác trên nhánh bridge/kaitun-draco-room."
        )
        return True
    if value == "/input":
        add_message(
            "SYSTEM",
            "Lỗi Telex trong Termux: đường nhập terminal hiện không xử lý đầy đủ thao tác thay chữ (replaceText) "
            "mà Gboard Telex gửi sau khi gõ. Vì vậy, 'ee' có thể vẫn hiện thành 'ee' thay vì 'ê'. "
            "Text Input View và termux-dialog cũng không khắc phục được lỗi này trên máy của Đại ca. "
            "AI Room không tự thay 'ee' thành 'ê' vì sẽ làm sai tiếng Anh, tên riêng và lệnh. "
            "Tạm thời hãy soạn nội dung trong ứng dụng có Telex hoạt động, sao chép đoạn đã hoàn chỉnh rồi dán vào AI Room. "
            "Sửa tận gốc cần hỗ trợ InputConnection ở ứng dụng Termux; Python trong AI Room không thể tự xử lý thay."
        )
        return True
    if value == "/offline":
        add_message(
            "SYSTEM",
            "AI cục bộ: " + offline_ai.status_summary() + "\n"
            "Cài AI offline một lần bằng lệnh trong Termux: "
            "cd ~/kaitun-draco-room && bash setup_offline_termux.sh. "
            "Lệnh sẽ biên dịch llama.cpp và tải model Qwen3 khoảng 484 MB; "
            "khi cần offline, phòng chat tự khởi động llama-server. "
            "Cả hai vai local dùng cùng một model nhẹ, không phải dịch vụ ChatGPT/Gemini đám mây."
        )
        return True
    if value == "/budget":
        add_message("SYSTEM", _budget_summary())
        return True
    if value == "/status":
        add_message("SYSTEM", _status_text())
        return True
    if value == "/github":
        try:
            import github_bridge
            head = github_bridge.verify_connection()
            add_message(
                "SYSTEM",
                "GitHub đã kết nối: Chiuluonrb1/kaitun-draco / "
                + github_bridge.BRANCH + " ("
                + head[:8] + "). Chỉ thao tác trên nhánh này."
            )
        except Exception:
            add_message(
                "SYSTEM",
                "GitHub chưa kết nối. Cần Fine-grained PAT có Contents: Read and write "
                "cho đúng repository. Nếu token cũ sai, cấu hình lại bằng "
                "python setup_github.py --replace. Token được nhập ẩn."
            )
        return True
    if value == "/keys":
        configured = secrets_store.configured_status()
        add_message(
            "SYSTEM",
            "OpenAI: " + ("đã lưu" if configured["openai"] else "chưa có")
            + "; Gemini: " + ("đã lưu" if configured["gemini"] else "chưa có")
            + ". Không hiển thị giá trị khóa."
        )
        return True
    if value == "/count":
        add_message(
            "SYSTEM", f"Tổng số tin nhắn đã lưu: {storage.count_messages()}."
        )
        return True
    if value == "/lichsu" or value == "/history":
        recent = storage.get_history(limit=8)
        lines = [f"Tổng đã lưu: {storage.count_messages()} tin. 8 tin gần nhất:"]
        for item in recent:
            sender = str(item.get("sender", "SYSTEM")).upper()
            content = str(item.get("content", "")).replace("\n", " ")
            if sender == "FILE":
                content = content.split("Nội dung trích xuất", 1)[0].strip()
            lines.append(f"[{format_timestamp(item.get('created_at'))}] {display_name(sender)}: {content[:150]}")
        add_message("SYSTEM", "\n".join(lines))
        return True
    if value == "/file":
        pick_and_attach_file()
        return True
    if value == "/setup":
        add_message(
            "SYSTEM",
            "Thoát phòng bằng Ctrl+X, sau đó chạy: python setup_keys.py. "
            "Khóa được nhập ẩn, không gửi vào chat."
        )
        return True
    if value == "/save" or value.startswith("/save "):
        try:
            result = save_text_file(command[len("/save"):])
            add_message("SYSTEM", result)
        except Exception as exc:
            add_message("SYSTEM", f"Không xuất được TXT: {exc}")
        return True
    return False


def send_message() -> None:
    if chat_box is None:
        return
    value = unicodedata.normalize("NFC", chat_box.text.strip())
    if not value:
        return

    if value.startswith("/") and handle_command(value):
        if value != "/tiengviet":
            chat_box.text = ""
        return
    if len(value) > 6000:
        add_message("SYSTEM", "Tin nhắn quá dài. Giới hạn hiện tại là 6.000 ký tự.")
        return
    chat_box.text = ""
    add_message("YOU", value)
    if debate_active.is_set():
        debate_interrupt.set()
        add_message(
            "GPT",
            "Đã tạm dừng vòng phản biện hiện tại để ưu tiên tin nhắn mới của Đại ca. "
            "Sau khi xử lý yêu cầu mới, Đại ca có thể bảo tiếp tục hoặc bỏ qua phần đang dở."
        )
    task_queue.put(value)


def build_app() -> Application:
    global chat_box, message_view, follow_latest
    follow_latest = True
    chat_box = TextArea(
        height=3,
        prompt="Đại ca: ",
        multiline=False,
        wrap_lines=True,
    )
    message_view = Window(
        content=FormattedTextControl(
            render_messages,
            get_cursor_position=message_cursor_position,
            show_cursor=False,
        ),
        wrap_lines=True,
        always_hide_cursor=True,
        allow_scroll_beyond_bottom=True,
    )
    style = Style.from_dict({
        "you": "bold #00ffff",
        "gpt": "bold #00afff",
        "gemini": "bold #00ff00",
        "system": "#aaaaaa",
    })
    root = HSplit([
        Window(
            content=FormattedTextControl(
                lambda: [("class:system", f" {TITLE} ")]
            ),
            height=1,
        ),
        message_view,
        Window(height=1, char="-"),
        chat_box,
    ])
    key_bindings = KeyBindings()

    @key_bindings.add("c-x")
    def exit_room(event):
        event.app.exit()

    @key_bindings.add("c-c")
    def exit_ctrl_c(event):
        event.app.exit()

    def scroll_history(delta: int) -> None:
        global follow_latest
        if message_view is None:
            return
        follow_latest = False
        current = int(getattr(message_view, "vertical_scroll", 0) or 0)
        message_view.vertical_scroll = max(0, current + delta)
        event_app = app
        if event_app is not None:
            event_app.invalidate()

    @key_bindings.add("pageup")
    def history_page_up(event):
        scroll_history(-12)

    @key_bindings.add("pagedown")
    def history_page_down(event):
        scroll_history(12)

    @key_bindings.add("c-up")
    def history_line_up(event):
        scroll_history(-3)

    @key_bindings.add("c-down")
    def history_line_down(event):
        scroll_history(3)

    @key_bindings.add("home")
    def history_to_top(event):
        global follow_latest
        follow_latest = False
        if message_view is not None:
            message_view.vertical_scroll = 0
        event.app.invalidate()

    @key_bindings.add("end")
    def history_to_latest(event):
        global follow_latest
        follow_latest = True
        if message_view is not None:
            message_view.vertical_scroll = 0
        event.app.invalidate()

    @key_bindings.add("enter")
    def enter_message(event):
        send_message()

    return Application(
        layout=Layout(root),
        key_bindings=key_bindings,
        style=style,
        full_screen=True,
        mouse_support=True,
    )


def main() -> int:
    global app, worker_thread
    mode = sys.argv[1] if len(sys.argv) > 1 else "--chat"
    if mode == "--menu":
        control_menu()
        return 0
    if mode == "--history":
        show_history_console()
        return 0
    if mode == "--install-shell":
        install_shell_commands()
        return 0
    if mode != "--chat":
        print("Cú pháp: python room.py [--chat|--menu|--history|--install-shell]")
        return 2
    ensure_budget_configuration()
    load_history()
    if not messages:
        add_message("SYSTEM", "Chào mừng Đại ca đến với Nhóm 2 thằng tay sai!")
        add_message(
            "SYSTEM",
            "Lịch sử được lưu tự động. Có API key thì dùng ChatGPT/Gemini online; "
            "khi mất mạng sẽ tự dùng AI cục bộ nếu llama-server đã được cài và chạy. "
            "Gõ /offline để xem cách bật AI cục bộ."
        )

    app = build_app()
    worker_thread = threading.Thread(
        target=_ai_worker, name="kaitun-ai-worker", daemon=True
    )
    worker_thread.start()
    menu_requested = False
    try:
        menu_requested = app.run() == "menu"
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        stop_event.set()
        while True:
            try:
                task_queue.get_nowait()
                task_queue.task_done()
            except queue.Empty:
                break
        task_queue.put(None)
        if worker_thread is not None:
            # Wait for an in-flight request (bounded by HTTP_TIMEOUT_SECONDS).
            # stop_event prevents starting the next provider after it returns.
            worker_thread.join(timeout=HTTP_TIMEOUT_SECONDS + 10)
    print("\nĐã thoát Nhóm 2 thằng tay sai.")
    if menu_requested:
        control_menu()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
