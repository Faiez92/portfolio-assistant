"""Application settings, loaded from environment variables and an optional .env file."""

from functools import lru_cache

from pydantic import SecretStr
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

    # LLM / RAG
    llm_provider: str = "mistral"
    # SecretStr: masked in repr/logs; read only via .get_secret_value().
    mistral_api_key: SecretStr | None = None
    chat_model: str = "mistral-small-latest"
    analysis_model: str = "mistral-large-latest"
    embedding_model: str = "mistral-embed"
    llm_timeout_s: float = 15.0
    llm_max_retries: int = 1


@lru_cache
def get_settings() -> Settings:
    return Settings()
