from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://fantasy:fantasy@localhost:5432/fantasy_copilot"
    database_url_sync: str = "postgresql://fantasy:fantasy@localhost:5432/fantasy_copilot"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "dev-only-change-me"
    access_token_expire_minutes: int = 720
    refresh_token_expire_days: int = 14
    anthropic_api_key: str = ""
    cors_origins: str = "http://localhost:3000"
    environment: str = "local"
    sleeper_base_url: str = "https://api.sleeper.app/v1"
    enable_dynasty_trade_mode: bool = True
    # Fernet key (url-safe base64 32-byte). Empty = derive from secret_key for local/dev.
    token_encryption_key: str = ""
    yahoo_client_id: str = ""
    yahoo_client_secret: str = ""
    yahoo_redirect_uri: str = "http://localhost:8000/api/v1/oauth/yahoo/callback"
    espn_base_url: str = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
