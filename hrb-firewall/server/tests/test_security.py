import time

from app.config import settings

from app.security import decrypt_mfa_secret, encrypt_mfa_secret, hash_password, issue_access_token, verify_access_token, verify_password, verify_totp


def test_password_hash_and_verify():
    encoded = hash_password("A-long-unique-passphrase-42")
    assert encoded.startswith("scrypt$")
    assert verify_password("A-long-unique-passphrase-42", encoded)
    assert not verify_password("wrong-password", encoded)


def test_short_password_rejected():
    try:
        hash_password("short")
    except ValueError:
        pass
    else:
        raise AssertionError("short password accepted")


def test_signed_token_roundtrip_and_tamper_rejected():
    secret = "local-test-secret-that-is-at-least-32-bytes"
    token = issue_access_token("17", "viewer", secret, ttl=60)
    assert verify_access_token(token, secret)["sub"] == "17"
    assert verify_access_token(token + "x", secret) is None
    assert verify_access_token(token, "different-secret-that-is-long-enough") is None


def test_expired_token_rejected():
    secret = "local-test-secret-that-is-at-least-32-bytes"
    token = issue_access_token("17", "viewer", secret, ttl=-1)
    assert verify_access_token(token, secret) is None


def test_totp_rfc6238_sha1_vector():
    # RFC 6238 test secret, 8-digit vectors reduced to the 6-digit profile.
    assert verify_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "287082", at=59)


def test_mfa_secret_encryption_at_rest():
    old = settings.encryption_key
    settings.encryption_key = "unit-test-encryption-key-that-is-long-enough"
    try:
        secret = "JBSWY3DPEHPK3PXP"
        encrypted = encrypt_mfa_secret(secret)
        assert encrypted != secret
        assert decrypt_mfa_secret(encrypted) == secret
        assert decrypt_mfa_secret(encrypted) != encrypted
    finally:
        settings.encryption_key = old
