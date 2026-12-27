import json
import os
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "kaitun-draco-room"
KEY_FILE = CONFIG_DIR / "keys.json"

def load_keys():
    if not KEY_FILE.exists():
        return {}
    try:
        with KEY_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Cấu hình key không hợp lệ")
        return {
            "openai": str(data.get("openai", "")).strip(),
            "gemini": str(data.get("gemini", "")).strip(),
        }
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("Không đọc được kho API key an toàn") from exc

def save_keys(keys):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)

    clean = {
        "openai": str(keys.get("openai", "")).strip(),
        "gemini": str(keys.get("gemini", "")).strip(),
    }

    temp = CONFIG_DIR / "keys.json.tmp"
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, KEY_FILE)
        os.chmod(KEY_FILE, 0o600)
    finally:
        if temp.exists():
            temp.unlink()

def configured_status():
    keys = load_keys()
    return {
        "openai": bool(keys.get("openai")),
        "gemini": bool(keys.get("gemini")),
    }
