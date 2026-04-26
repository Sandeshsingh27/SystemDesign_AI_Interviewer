"""Minimal OpenAI-compatible client for GitHub Models.

GitHub Models exposes an OpenAI-style /chat/completions endpoint at
https://models.github.ai/inference, authenticated with a GitHub PAT
(fine-grained: `models: read`, or a classic PAT with `read:user`).

Docs: https://docs.github.com/en/github-models
Marketplace: https://github.com/marketplace/models

We only implement what the evaluator needs: a JSON-mode `chat_structured`
call. No streaming, no tools.
"""
from __future__ import annotations

import json
import re
import ssl
from typing import List, Dict, Any, Optional, Type, TypeVar

import certifi
import httpx
from pydantic import BaseModel, ValidationError

from backend.config import get_settings
from backend.llm.ollama_client import OllamaError  # reuse the same exception type

T = TypeVar("T", bound=BaseModel)


class GitHubModelsClient:
    """OpenAI-compatible client targeting GitHub Models."""

    def __init__(
        self,
        token: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
    ):
        s = get_settings()
        self.token = token or s.GITHUB_TOKEN
        self.model = model or s.GITHUB_MODELS_MODEL
        self.base_url = (base_url or s.GITHUB_MODELS_BASE_URL).rstrip("/")
        self.timeout = timeout or s.GITHUB_MODELS_TIMEOUT
        if not self.token:
            raise OllamaError(
                "GITHUB_TOKEN is empty. Create a fine-grained PAT with "
                "'models: read' permission and set GITHUB_TOKEN in .env."
            )

    async def _chat_json(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.2,
    ) -> str:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # TLS configuration. On Windows, Python's default SSL context often
        # can't find the system trust store, so we point it at certifi's
        # bundled CA list. Allow override via GITHUB_CA_BUNDLE (corporate
        # root CA) or full disable via GITHUB_SSL_VERIFY=false.
        s = get_settings()
        if not s.GITHUB_SSL_VERIFY:
            verify: Any = False
        else:
            ca_path = s.GITHUB_CA_BUNDLE or certifi.where()
            verify = ssl.create_default_context(cafile=ca_path)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, verify=verify) as client:
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
        except httpx.ReadTimeout as e:
            raise OllamaError(
                f"GitHub Models timed out after {self.timeout}s "
                f"(model='{self.model}')."
            ) from e
        except httpx.ConnectError as e:
            raise OllamaError(
                f"Cannot reach GitHub Models at {self.base_url}: {e}"
            ) from e
        except httpx.HTTPStatusError as e:
            body = ""
            try:
                body = e.response.text[:500]
            except Exception:
                pass
            raise OllamaError(
                f"GitHub Models HTTP {e.response.status_code} "
                f"(model='{self.model}'): {body or 'no body'}"
            ) from e
        except httpx.HTTPError as e:
            raise OllamaError(
                f"GitHub Models request failed ({type(e).__name__}: {e})."
            ) from e

        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise OllamaError(f"Unexpected GitHub Models response: {data}") from e

    async def chat_structured(
        self,
        messages: List[Dict[str, str]],
        schema: Type[T],
        *,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> T:
        attempts: List[Dict[str, str]] = list(messages)
        last_err: Optional[str] = None

        for _ in range(max_retries + 1):
            raw = await self._chat_json(attempts, temperature=temperature)
            parsed = _extract_json(raw)
            if parsed is not None:
                try:
                    return schema.model_validate(parsed)
                except ValidationError as ve:
                    last_err = str(ve)
            else:
                last_err = "Could not parse JSON from model output."

            attempts = list(messages) + [
                {
                    "role": "user",
                    "content": (
                        "Your previous response could not be parsed.\n"
                        f"Error: {last_err}\n"
                        "Return ONLY a single valid JSON object that conforms "
                        "exactly to the requested schema. No prose."
                    ),
                }
            ]

        raise OllamaError(
            f"GitHub Models: failed to get valid structured output. "
            f"Last error: {last_err}"
        )


def _extract_json(text: str) -> Optional[dict]:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
