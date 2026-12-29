from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = Field(default="development", validation_alias="HRB_ENV")
    bind_host: str = Field(default="127.0.0.1", validation_alias="HRB_BIND_HOST")
    bind_port: int = Field(default=8000, validation_alias="HRB_BIND_PORT")
    log_level: str = Field(default="info", validation_alias="HRB_LOG_LEVEL")
    database_url: str = Field(default="sqlite:///./hrb-firewall-dev.db", validation_alias="HRB_DATABASE_URL")
    redis_url: str = Field(default="redis://127.0.0.1:6379/0", validation_alias="HRB_REDIS_URL")
    jwt_secret: str = Field(default="", validation_alias="HRB_JWT_SECRET")
    encryption_key: str = Field(default="", validation_alias="HRB_ENCRYPTION_KEY")
    token_ttl_seconds: int = Field(default=900, validation_alias="HRB_TOKEN_TTL_SECONDS")
    cors_origins: str = Field(default="http://localhost:5173", validation_alias="HRB_CORS_ORIGINS")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def validate_for_startup(self) -> None:
        if self.environment.lower() == "production":
            if len(self.jwt_secret.encode("utf-8")) < 32:
                raise RuntimeError("HRB_JWT_SECRET must contain at least 32 bytes in production")
            if len(self.encryption_key.encode("utf-8")) < 32:
                raise RuntimeError("HRB_ENCRYPTION_KEY must contain at least 32 bytes in production")
            if self.database_url.startswith("sqlite:"):
                raise RuntimeError("SQLite is not supported for production deployments")
            if self.token_ttl_seconds > 1800 or self.token_ttl_seconds < 300:
                raise RuntimeError("Production access token TTL must be between 300 and 1800 seconds")
            origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
            if not origins or any(not item.startswith("https://") or item == "*" for item in origins):
                raise RuntimeError("Production CORS origins must be explicit HTTPS origins")


settings = Settings()
