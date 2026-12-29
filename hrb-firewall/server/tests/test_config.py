import base64

import pytest

from app.config import Settings


def production_settings(**overrides):
    values = {
        "environment": "production",
        "jwt_secret": "a" * 48,
        "encryption_key": base64.urlsafe_b64encode(b"b" * 32).decode("ascii"),
        "database_url": "postgresql+psycopg://hrb:" + ("d" * 40) + "@db:5432/hrb",
        "token_ttl_seconds": 900,
        "cors_origins": "https://admin.example.com",
    }
    values.update(overrides)
    return Settings.model_construct(**values)


def test_production_accepts_independent_strong_keys_and_https_origin():
    production_settings().validate_for_startup()


@pytest.mark.parametrize("field,value", [
    ("jwt_secret", "REPLACE_WITH_AT_LEAST_32_RANDOM_BYTES"),
    ("encryption_key", "REPLACE_WITH_A_DIFFERENT_RANDOM_32_BYTE_SECRET"),
])
def test_production_rejects_placeholder_secrets(field, value):
    with pytest.raises(RuntimeError):
        production_settings(**{field: value}).validate_for_startup()


def test_production_rejects_reused_keys():
    with pytest.raises(RuntimeError):
        production_settings(jwt_secret=base64.urlsafe_b64encode(b"a" * 32).decode("ascii"), encryption_key=base64.urlsafe_b64encode(b"a" * 32).decode("ascii")).validate_for_startup()


def test_production_rejects_sqlite_and_http_cors():
    with pytest.raises(RuntimeError):
        production_settings(database_url="postgresql+psycopg://hrb:REPLACE_WITH_A_LONG_RANDOM_PASSWORD@db:5432/hrb").validate_for_startup()
    with pytest.raises(RuntimeError):
        production_settings(database_url="sqlite:///./test.db").validate_for_startup()
    with pytest.raises(RuntimeError):
        production_settings(cors_origins="http://admin.example.com").validate_for_startup()
