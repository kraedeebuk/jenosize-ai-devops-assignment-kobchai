"""Application settings, loaded from environment variables (and an optional local .env)."""

from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required: no default on purpose so a missing value fails fast at startup.
    database_url: str = Field(min_length=1)

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = Field(default=384, gt=0)
    fastembed_cache_dir: str | None = None

    chunk_size: int = Field(default=800, ge=100)
    chunk_overlap: int = Field(default=100, ge=0)

    top_k: int = Field(default=4, ge=1, le=20)
    min_score: float = Field(default=0.6, ge=0.0, le=1.0)

    # In-process, per client. See app/ratelimit.py and SECURITY.md for multi-replica limits.
    rate_limit_enabled: bool = True
    rate_limit_ask_per_minute: int = Field(default=60, ge=1)
    rate_limit_ingest_per_minute: int = Field(default=5, ge=1)
    rate_limit_max_clients: int = Field(default=10_000, ge=100)
    # Use the last X-Forwarded-For entry (only with exactly one trusted proxy in front).
    rate_limit_trust_forwarded_for: bool = False

    # Answer provider switch. Only "mock" exists; unknown values fail at startup.
    llm_provider: str = "mock"

    docs_dir: str = "data/docs"
    log_level: str = "INFO"

    @field_validator("llm_provider")
    @classmethod
    def _check_provider(cls, v: str) -> str:
        from app.services.answer_provider import PROVIDERS  # local import: avoids a cycle

        v = v.strip().lower()
        if v not in PROVIDERS:
            raise ValueError(
                f"unknown LLM_PROVIDER {v!r}; supported values: {', '.join(sorted(PROVIDERS))}"
            )
        return v

    @model_validator(mode="after")
    def _check_chunking(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
