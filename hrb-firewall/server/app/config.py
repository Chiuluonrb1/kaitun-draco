from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = "development"
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    log_level: str = "info"
    database_url: str = "sqlite:///./hrb-firewall-dev.db"
    redis_url: str = "redis://127.0.0.1:6379/0"
    jwt_secret: str = ""

    model_config = SettingsConfigDict(env_prefix="HRB_", env_file=".env", extra="ignore")

    def validate_for_startup(self) -> None:
        if self.environment.lower() == "production":
            if len(self.jwt_secret.encode("utf-8")) < 32:
                raise RuntimeError("HRB_JWT_SECRET must contain at least 32 bytes in production")
            if "CHANGE_ME" in self.database_url or "localhost" in self.database_url:
                raise RuntimeError("Configure a private production database URL")


settings = Settings()
