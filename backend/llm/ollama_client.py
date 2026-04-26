import json
import re
from typing import List, Dict, Any, Optional, Type, TypeVar, AsyncIterator

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import get_settings

T = TypeVar("T", bound=BaseModel)


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    """Thin async wrapper around Ollama's /api/chat endpoint."""

    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None):
        s = get_settings()
        self.base_url = (base_url or s.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or s.OLLAMA_MODEL
        self.timeout = s.OLLAMA_TIMEOUT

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
            "stream": False,
            "options": {"temperature": temperature},
        }
        if json_mode:
            payload["format"] = "json"

        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.ReadTimeout as e:
            raise OllamaError(
                f"Ollama timed out after {self.timeout}s (model='{self.model}'). "
                "The transcript may be too long for this model. "
                "Increase OLLAMA_TIMEOUT in .env or use a smaller/faster model."
            ) from e
        except httpx.ConnectError as e:
            raise OllamaError(
                f"Cannot reach Ollama at {self.base_url}. Is `ollama serve` running?"
            ) from e
        except httpx.HTTPStatusError as e:
            body = ""
            try:
                body = e.response.text[:500]
            except Exception:
                pass
            raise OllamaError(
                f"Ollama HTTP {e.response.status_code} (model='{self.model}'): {body or 'no body'}"
            ) from e
        except httpx.HTTPError as e:
            raise OllamaError(
                f"Ollama request failed ({type(e).__name__}: {e or 'no detail'})."
            ) from e

        msg = data.get("message", {})
        content = msg.get("content", "")
        if not content:
            raise OllamaError(f"Empty response from Ollama: {data}")
        return content

    async def chat_stream(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        """Yield content tokens as they are produced by the model."""
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        }
        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if "error" in obj:
                            raise OllamaError(f"Ollama returned error: {obj['error']}")
                        chunk = (obj.get("message") or {}).get("content", "")
                        if chunk:
                            yield chunk
                        if obj.get("done"):
                            break
        except httpx.ReadTimeout as e:
            raise OllamaError(
                f"Ollama timed out after {self.timeout}s while streaming "
                f"(model='{self.model}'). Increase OLLAMA_TIMEOUT in .env or use a smaller model."
            ) from e
        except httpx.RemoteProtocolError as e:
            raise OllamaError(
                f"Ollama closed the connection mid-stream (model='{self.model}'). "
                "Likely out of memory/VRAM, the model crashed, or `ollama serve` restarted. "
                "Check the Ollama terminal logs."
            ) from e
        except httpx.ConnectError as e:
            raise OllamaError(
                f"Cannot reach Ollama at {self.base_url}. Is `ollama serve` running?"
            ) from e
        except httpx.HTTPStatusError as e:
            body = ""
            try:
                body = (await e.response.aread()).decode(errors="ignore")[:500]
            except Exception:
                pass
            raise OllamaError(
                f"Ollama HTTP {e.response.status_code} (model='{self.model}'): {body or 'no body'}"
            ) from e
        except httpx.HTTPError as e:
            raise OllamaError(
                f"Ollama stream failed ({type(e).__name__}: {e or 'no detail'})."
            ) from e

    async def chat_structured(
        self,
        messages: List[Dict[str, str]],
        schema: Type[T],
        *,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> T:
        """Get a Pydantic-validated structured object back from the model."""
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
                        "Return ONLY a single valid JSON object that conforms exactly "
                        "to the requested schema. No prose, no markdown."
                    ),
                }
            ]

        raise OllamaError(f"Failed to get valid structured output. Last error: {last_err}")


def _extract_json(text: str) -> Optional[dict]:
    text = text.strip()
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
