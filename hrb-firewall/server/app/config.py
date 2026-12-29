import hmac
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = Field(default="development", validation_alias="HRB_ENV")
    bind_host: str = Field(default="127.0.0.1", validation_alias="HRB_BIND_HOST")
    bind_port: int = Field(default=8000, validation_alias="HRB_BIND_PORT")
    log_level: str = Field(default="info", validation_alias="HRB_LOG_LEVEL")
    database_url: str = Field(default="sqlite:///./hrb-firewall-dev.db", validation_alias="HRB_DATABASE_URL")
    jwt_secret: str = Field(default="", validation_alias="HRB_JWT_SECRET")
    encryption_key: str = Field(default="", validation_alias="HRB_ENCRYPTION_KEY")
    token_ttl_seconds: int = Field(default=900, validation_alias="HRB_TOKEN_TTL_SECONDS")
    cors_origins: str = Field(default="http://localhost:5173", validation_alias="HRB_CORS_ORIGINS")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def validate_for_startup(self) -> None:
        if self.environment.lower() == "production":
            jwt_value = self.jwt_secret.strip()
            encryption_value = self.encryption_key.strip()
            placeholders = ("REPLACE_WITH", "CHANGE_ME", "USE_A_DIFFERENT", "YOUR_SECRET", "EXAMPLE", "GENERATE_WITH")
            if len(jwt_value.encode("utf-8")) < 32 or any(marker in jwt_value.upper() for marker in placeholders):
                raise RuntimeError("HRB_JWT_SECRET must be a unique random value of at least 32 bytes")
            if len(encryption_value.encode("utf-8")) < 32 or any(marker in encryption_value.upper() for marker in placeholders):
                raise RuntimeError("HRB_ENCRYPTION_KEY must be a generated Fernet key")
            try:
                Fernet(encryption_value.encode("ascii"))
            except (ValueError, UnicodeEncodeError):
                raise RuntimeError("HRB_ENCRYPTION_KEY must be a valid URL-safe base64 Fernet key")
            if hmac.compare_digest(jwt_value, encryption_value):
                raise RuntimeError("JWT and encryption keys must be different")
            database = urlsplit(self.database_url)
            database_password = database.password or ""
            if (
                database.scheme != "postgresql+psycopg"
                or not database.hostname
                or len(database_password) < 32
                or any(marker in database_password.upper() for marker in placeholders)
            ):
                raise RuntimeError("Production requires PostgreSQL+psycopg with a unique password of at least 32 characters")
            if self.token_ttl_seconds > 1800 or self.token_ttl_seconds < 300:
                raise RuntimeError("Production access token TTL must be between 300 and 1800 seconds")
            origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
            if not origins or any(not item.startswith("https://") or item == "*" for item in origins):
                raise RuntimeError("Production CORS origins must be explicit HTTPS origins")


settings = Settings()
