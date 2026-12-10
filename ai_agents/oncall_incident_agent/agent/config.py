"""Settings from .env / environment. One switch (LLM_PROVIDER) picks the model."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
LOCAL_PROVIDERS = {"ollama", "foundry_local"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    llm_provider: str = "ollama"  # ollama | foundry_local | openai | anthropic
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen3-oncall:8b"  # qwen3:8b with num_ctx 32768 (cli.py setup-ollama)
    local_model_alias: str = "qwen2.5-7b"  # Foundry Local alias; port + variant id are discovered at runtime
    openai_api_key: str = ""
    openai_model: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = ""
    mockprod_url: str = "http://127.0.0.1:8099"
    otel_exporter_otlp_endpoint: str = ""

    @property
    def is_local(self) -> bool:
        return self.llm_provider in LOCAL_PROVIDERS


@lru_cache
def get_settings() -> Settings:
    return Settings()
