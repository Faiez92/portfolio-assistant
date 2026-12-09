"""Application settings, loaded from environment variables and an optional .env file."""

from functools import lru_cache
from ipaddress import ip_network

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_BLOCKED_CATEGORIES = [
    "sexual",
    "hate_and_discrimination",
    "violence_and_threats",
    "dangerous_and_criminal_content",
    "selfharm",
]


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

    # Moderation (fails open: if the call errors, the question is answered anyway)
    moderation_model: str = "mistral-moderation-latest"
    moderation_timeout_s: float = 5.0
    moderation_blocked_categories: list[str] = DEFAULT_BLOCKED_CATEGORIES

    # Abuse protection (in-memory: assumes a single worker process)
    rate_limit_per_minute: int = 10
    rate_limit_per_day: int = 100
    global_daily_llm_cap: int = 500
    # IPs/CIDRs of reverse proxies allowed to set X-Forwarded-For. Empty = ignore the header.
    trusted_proxies: list[str] = []
    # Salt for hashing client IPs in logs and rate-limit keys. Empty = random per process.
    ip_hash_salt: SecretStr | None = None

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard_origin(cls, origins: list[str]) -> list[str]:
        if any(o.strip() == "*" for o in origins):
            raise ValueError("CORS_ORIGINS must list explicit origins; '*' is not allowed")
        return origins

    @field_validator("trusted_proxies")
    @classmethod
    def _valid_networks(cls, proxies: list[str]) -> list[str]:
        for proxy in proxies:
            ip_network(proxy, strict=False)  # raises ValueError on bad input
        return proxies


@lru_cache
def get_settings() -> Settings:
    return Settings()
