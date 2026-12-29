import base64
import hashlib
import hashlib
import hmac
import json
import secrets
import struct
import time
from typing import Any
from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + _b64(salt) + "$" + _b64(digest)


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt_text, digest_text = encoded.split("$", 2)
        if algorithm != "scrypt":
            return False
        salt = _unb64(salt_text)
        expected = _unb64(digest_text)
        actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def issue_access_token(subject: str, role: str, secret: str, ttl: int = 900) -> str:
    if len(secret.encode()) < 32:
        raise ValueError("Signing secret must contain at least 32 bytes")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": subject, "role": role, "iat": now, "exp": now + ttl, "jti": secrets.token_urlsafe(16)}
    head = _b64(json.dumps(header, separators=(",", ":")).encode())
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    message = f"{head}.{body}".encode()
    signature = hmac.new(secret.encode(), message, hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(signature)}"


def verify_access_token(token: str, secret: str) -> dict[str, Any] | None:
    try:
        head, body, signature = token.split(".")
        message = f"{head}.{body}".encode()
        expected = hmac.new(secret.encode(), message, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            return None
        header = json.loads(_unb64(head))
        payload = json.loads(_unb64(body))
        if header != {"alg": "HS256", "typ": "JWT"}:
            return None
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= int(time.time()):
            return None
        if not isinstance(payload.get("sub"), str) or not isinstance(payload.get("jti"), str):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def verify_totp(secret_b32: str, code: str, at: int | None = None) -> bool:
    if len(code) != 6 or not code.isdigit():
        return False
    try:
        key = base64.b32decode(secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8))
    except Exception:
        return False
    counter = int((at if at is not None else time.time()) // 30)
    for offset in (-1, 0, 1):
        digest = hmac.new(key, struct.pack(">Q", counter + offset), hashlib.sha1).digest()
        index = digest[-1] & 0x0F
        number = (struct.unpack(">I", digest[index:index + 4])[0] & 0x7FFFFFFF) % 1_000_000
        if hmac.compare_digest(f"{number:06d}", code):
            return True
    return False


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _mfa_cipher() -> Fernet:
    if len(settings.encryption_key.encode()) < 32:
        raise RuntimeError("HRB_ENCRYPTION_KEY must contain at least 32 bytes")
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.encryption_key.encode()).digest())
    return Fernet(key)


def encrypt_mfa_secret(secret: str) -> str:
    return _mfa_cipher().encrypt(secret.encode()).decode()


def decrypt_mfa_secret(ciphertext: str) -> str:
    try:
        return _mfa_cipher().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Stored MFA secret cannot be decrypted; check encryption-key continuity") from exc


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
