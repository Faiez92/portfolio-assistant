"""Application settings, loaded from environment variables and an optional .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Portfolio Assistant API"
    environment: str = "development"
    # In .env, provide as JSON: CORS_ORIGINS=["https://a.com","http://localhost:8000"]
    cors_origins: list[str] = [
        "https://faiez92.github.io",
        "http://localhost:8000",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
