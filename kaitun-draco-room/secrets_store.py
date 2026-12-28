"""Local-only API key storage for Termux.

Keys are never stored in the project directory, printed, or synchronized.
"""
import json
import os
import stat
import tempfile
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "kaitun-draco-room"
KEY_FILE = CONFIG_DIR / "keys.json"


def _ensure_private_directory() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    if CONFIG_DIR.is_symlink() or not CONFIG_DIR.is_dir():
        raise RuntimeError("Thư mục cấu hình khóa không an toàn.")
    os.chmod(CONFIG_DIR, 0o700)


def _clean_value(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Giá trị API key không hợp lệ.")
    value = value.strip()
    if len(value) > 4096:
        raise ValueError("API key vượt giới hạn độ dài.")
    return value


def load_keys() -> dict[str, str]:
    if not KEY_FILE.exists():
        return {}
    _ensure_private_directory()
    if KEY_FILE.is_symlink():
        raise RuntimeError("Từ chối đọc API key qua symbolic link.")

    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(KEY_FILE), flags)
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise RuntimeError("Tệp API key không phải tệp thường.")
            os.chmod(KEY_FILE, 0o600)
            data = json.load(stream)
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise RuntimeError("Không đọc được kho API key an toàn.") from exc

    if not isinstance(data, dict):
        raise RuntimeError("Cấu hình API key không hợp lệ.")
    return {
        "openai": _clean_value(data.get("openai", "")),
        "gemini": _clean_value(data.get("gemini", "")),
    }


def save_keys(keys) -> None:
    if not isinstance(keys, dict):
        raise ValueError("Danh sách API key không hợp lệ.")
    _ensure_private_directory()
    clean = {
        "openai": _clean_value(keys.get("openai", "")),
        "gemini": _clean_value(keys.get("gemini", "")),
    }

    fd, temp_name = tempfile.mkstemp(
        prefix="keys.", suffix=".tmp", dir=str(CONFIG_DIR)
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(clean, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, KEY_FILE)
        os.chmod(KEY_FILE, 0o600)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def configured_status() -> dict[str, bool]:
    keys = load_keys()
    return {
        "openai": bool(keys.get("openai")),
        "gemini": bool(keys.get("gemini")),
    }
