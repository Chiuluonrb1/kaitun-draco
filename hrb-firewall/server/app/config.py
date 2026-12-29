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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def validate_for_startup(self) -> None:
        if self.environment.lower() == "production":
            if len(self.jwt_secret.encode("utf-8")) < 32:
                raise RuntimeError("HRB_JWT_SECRET must contain at least 32 bytes in production")
            if "CHANGE_ME" in self.database_url or "localhost" in self.database_url:
                raise RuntimeError("Configure a private production database URL")


settings = Settings()
