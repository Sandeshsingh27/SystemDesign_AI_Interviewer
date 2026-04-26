"""OpenAI-compatible client for GitHub Models.

GitHub Models exposes an OpenAI-style /chat/completions endpoint at
https://models.github.ai/inference, authenticated with a GitHub PAT
(fine-grained: `models: read`, or a classic PAT with `read:user`).

Docs: https://docs.github.com/en/github-models
Marketplace: https://github.com/marketplace/models
"""
from __future__ import annotations

import json
import re
import ssl
from typing import List, Dict, Any, Optional, Type, TypeVar, AsyncIterator

import certifi
import httpx
from pydantic import BaseModel, ValidationError

from backend.config import get_settings
from backend.llm.ollama_client import OllamaError  # reuse the same exception type

T = TypeVar("T", bound=BaseModel)


class GitHubModelsClient:
    """OpenAI-compatible client targeting GitHub Models.

    Implements the same async interface as ``OllamaClient``:
    ``chat``, ``chat_stream``, ``chat_structured``.
    """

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

    # ---------- internals ----------
    def _verify(self):
        s = get_settings()
        if not s.GITHUB_SSL_VERIFY:
            return False
        ca_path = s.GITHUB_CA_BUNDLE or certifi.where()
        return ssl.create_default_context(cafile=ca_path)

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _wrap_http_error(self, e: Exception) -> OllamaError:
        if isinstance(e, httpx.ReadTimeout):
            return OllamaError(
                f"GitHub Models timed out after {self.timeout}s "
                f"(model='{self.model}')."
            )
        if isinstance(e, httpx.ConnectError):
            return OllamaError(f"Cannot reach GitHub Models at {self.base_url}: {e}")
        if isinstance(e, httpx.HTTPStatusError):
            body = ""
            try:
                body = e.response.text[:500]
            except Exception:
                pass
            return OllamaError(
                f"GitHub Models HTTP {e.response.status_code} "
                f"(model='{self.model}'): {body or 'no body'}"
            )
        return OllamaError(f"GitHub Models request failed ({type(e).__name__}: {e}).")

    # ---------- public API (matches OllamaClient) ----------
    async def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.4,
        json_mode: bool = False,
    ) -> str:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        url = f"{self.base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self.timeout, verify=self._verify()) as client:
                resp = await client.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as e:
            raise self._wrap_http_error(e) from e

        try:
            content = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise OllamaError(f"Unexpected GitHub Models response: {data}") from e
        if not content:
            raise OllamaError(f"Empty response from GitHub Models: {data}")
        return content

    async def chat_stream(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        """Stream tokens from GitHub Models using OpenAI-style SSE."""
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        url = f"{self.base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self.timeout, verify=self._verify()) as client:
                async with client.stream("POST", url, json=payload, headers=self._headers()) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        try:
                            delta = obj["choices"][0].get("delta") or {}
                        except (KeyError, IndexError, TypeError):
                            continue
                        chunk = delta.get("content") or ""
                        if chunk:
                            yield chunk
        except httpx.HTTPError as e:
            raise self._wrap_http_error(e) from e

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
            raw = await self.chat(attempts, temperature=temperature, json_mode=True)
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
