"""Build the Agent Framework chat client for the configured provider.

A fresh client per agent: the iteration limit lives on the client
(`function_invocation_configuration`), so stages must not share one.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

import httpx

from .config import Settings

LOCAL_API_KEY = "local-no-key"  # local servers ignore it; the OpenAI client just needs a value


class ProviderError(RuntimeError):
    pass


def _foundry_local_endpoint(alias: str) -> tuple[str, str]:
    """Foundry Local picks an ephemeral port and serves hardware-specific model ids.

    Discover both at runtime (same approach as pipeline_apps/document_triage_pipeline,
    copied rather than imported to keep this project self-contained).
    """
    try:
        out = subprocess.run(["foundry", "status", "--output", "json"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError as e:
        raise ProviderError("`foundry` CLI not on PATH. Install Foundry Local or set LLM_PROVIDER=ollama.") from e
    if out.returncode != 0:
        raise ProviderError(f"`foundry status` failed: {out.stderr.strip()}")
    service = json.loads(out.stdout).get("service", {})
    if not service.get("ready") or not service.get("webUrls"):
        raise ProviderError("Foundry service not ready. Start it with: foundry server start")
    base = service["webUrls"][0].rstrip("/") + "/v1"
    models = httpx.get(f"{base}/models", timeout=10).json().get("data", [])
    for m in models:
        if m.get("parent") == alias or m.get("id") == alias:
            return base, m["id"]
    raise ProviderError(f"No served model matches alias {alias!r}. Run: foundry model load {alias}")


def describe(settings: Settings) -> str:
    p = settings.llm_provider
    model = {
        "ollama": settings.ollama_model,
        "foundry_local": settings.local_model_alias,
        "openai": settings.openai_model,
        "anthropic": settings.anthropic_model,
    }.get(p, "?")
    return f"{p}:{model}"


def build_client(settings: Settings) -> Any:
    p = settings.llm_provider
    if p == "ollama":
        from agent_framework.openai import OpenAIChatCompletionClient

        return OpenAIChatCompletionClient(
            model=settings.ollama_model, base_url=settings.ollama_base_url, api_key=LOCAL_API_KEY
        )
    if p == "foundry_local":
        from agent_framework.openai import OpenAIChatCompletionClient

        base, model_id = _foundry_local_endpoint(settings.local_model_alias)
        return OpenAIChatCompletionClient(model=model_id, base_url=base, api_key=LOCAL_API_KEY)
    if p == "openai":
        from agent_framework.openai import OpenAIChatClient

        if not settings.openai_api_key or not settings.openai_model:
            raise ProviderError("Set OPENAI_API_KEY and OPENAI_MODEL in .env")
        return OpenAIChatClient(model=settings.openai_model, api_key=settings.openai_api_key)
    if p == "anthropic":
        from agent_framework.anthropic import AnthropicClient

        if not settings.anthropic_api_key or not settings.anthropic_model:
            raise ProviderError("Set ANTHROPIC_API_KEY and ANTHROPIC_MODEL in .env")
        return AnthropicClient(model=settings.anthropic_model, api_key=settings.anthropic_api_key)
    raise ProviderError(f"Unknown LLM_PROVIDER={p!r} (ollama | foundry_local | openai | anthropic)")
