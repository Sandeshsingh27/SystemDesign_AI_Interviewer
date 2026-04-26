"""Provider factory: pick an LLM client at runtime.

Both ``OllamaClient`` and ``GitHubModelsClient`` expose the same async
methods (``chat``, ``chat_stream``, ``chat_structured``), so callers can
treat the returned object as a duck-typed ``LLMClient``.
"""
from __future__ import annotations

from typing import Optional, Union

import httpx

from backend.config import get_settings
from backend.llm.ollama_client import OllamaClient, OllamaError
from backend.llm.github_models_client import GitHubModelsClient

LLMClient = Union[OllamaClient, GitHubModelsClient]

PROVIDERS = ("ollama", "github")


def make_client(
    provider: Optional[str] = None,
    model: Optional[str] = None,
    *,
    timeout: Optional[int] = None,
) -> LLMClient:
    """Build an LLM client. Defaults come from settings."""
    s = get_settings()
    name = (provider or "ollama").lower().strip()
    if name == "github":
        c = GitHubModelsClient(model=model, timeout=timeout)
        return c
    if name == "ollama":
        c = OllamaClient(model=model)
        if timeout is not None:
            c.timeout = timeout
        return c
    raise OllamaError(f"Unknown provider '{provider}'. Known: {PROVIDERS}")


# ----- discovery -----
def list_ollama_models() -> list[str]:
    s = get_settings()
    try:
        r = httpx.get(f"{s.OLLAMA_BASE_URL}/api/tags", timeout=5)
        r.raise_for_status()
        return sorted(m["name"] for m in r.json().get("models", []))
    except Exception:
        return []


def list_github_models() -> list[str]:
    s = get_settings()
    if not s.GITHUB_TOKEN:
        return []
    try:
        # Reuse the verify settings used by the client.
        import ssl

        import certifi

        if not s.GITHUB_SSL_VERIFY:
            verify = False
        else:
            verify = ssl.create_default_context(
                cafile=s.GITHUB_CA_BUNDLE or certifi.where()
            )
        r = httpx.get(
            "https://models.github.ai/catalog/models",
            headers={
                "Authorization": f"Bearer {s.GITHUB_TOKEN}",
                "Accept": "application/json",
            },
            verify=verify,
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        items = data if isinstance(data, list) else data.get("data", [])
        return sorted(m.get("id") or m.get("name") for m in items if (m.get("id") or m.get("name")))
    except Exception:
        return []


def discover() -> dict:
    s = get_settings()
    return {
        "providers": [
            {
                "name": "ollama",
                "label": "Ollama (local)",
                "available": True,
                "default_model": s.OLLAMA_MODEL,
                "models": list_ollama_models(),
            },
            {
                "name": "github",
                "label": "GitHub Models",
                "available": bool(s.GITHUB_TOKEN),
                "default_model": s.GITHUB_MODELS_MODEL,
                "models": list_github_models(),
            },
        ],
        "defaults": {
            "interview": {"provider": "ollama", "model": s.OLLAMA_MODEL},
            "evaluation": {
                "provider": (s.EVAL_PROVIDER or "ollama").lower(),
                "model": (
                    s.GITHUB_MODELS_MODEL
                    if (s.EVAL_PROVIDER or "").lower() == "github"
                    else (s.OLLAMA_EVAL_MODEL or s.OLLAMA_MODEL)
                ),
            },
        },
    }
