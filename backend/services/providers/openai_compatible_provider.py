"""OpenAI-compatible provider: self-hosted or local models (Ollama, llama.cpp, LM Studio, vLLM...).

Speaks the OpenAI chat-completions shape over HTTP, so using it needs no new
dependency: the configured base URL is expected to serve
``{base_url}/chat/completions``. The API key is optional because most local
servers do not check it.
"""
import json
import math
import re

import requests

from .base import LLMProvider


def _normalize_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    # Accept a full chat-completions URL too, not just the API root.
    suffix = "/chat/completions"
    if url.endswith(suffix):
        url = url[: -len(suffix)].rstrip("/")
    return url


def _retry_after_seconds(value) -> int:
    try:
        return max(1, math.ceil(float(value)))
    except (TypeError, ValueError):
        return 60


def _strip_fences(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
    return raw


def _message_content(message: dict) -> str:
    """Content may be a plain string or, on some servers, a list of parts."""
    content = message.get("content") or ""
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(part.get("text") or "")
        return "".join(parts)
    return content


def _error_message(resp) -> str:
    try:
        return resp.json().get("error", {}).get("message", resp.text[:200])
    except Exception:
        return resp.text[:200]


class OpenAICompatibleProvider(LLMProvider):
    """Provider for any OpenAI-compatible endpoint the user self-hosts."""

    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: int = 120):
        self.base_url = _normalize_base_url(base_url)
        self.model = model
        self.api_key = api_key or ""
        # Local generation is far slower than Groq's (a cold start can exceed
        # 120s); raise it with OPENAI_COMPATIBLE_TIMEOUT. gunicorn.conf.py
        # derives its worker timeout from the same variable (provider + 30s,
        # or GUNICORN_TIMEOUT if higher), so raising only this value is enough
        # under gunicorn too — a reverse proxy in front may still need its
        # own timeout raised (deploy/nginx.conf uses 300s).
        self.timeout = timeout or 120
        self.chat_url = f"{self.base_url}/chat/completions"
        self.models_url = f"{self.base_url}/models"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, system: str, user: str, max_tokens: int, temperature: float, **extra) -> dict:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            **extra,
        }

    def _post(self, payload: dict, stream: bool = False):
        return requests.post(
            self.chat_url,
            json=payload,
            headers=self._headers(),
            timeout=(5, self.timeout),
            stream=stream,
        )

    def _post_chat(self, system: str, user: str, max_tokens: int, temperature: float, stream: bool = False):
        """POST chat/completions, retrying once without ``response_format``
        when the server rejects that field (older local servers do)."""
        payload = self._payload(
            system, user, max_tokens, temperature,
            response_format={"type": "json_object"},
            **({"stream": True} if stream else {}),
        )
        resp = self._post(payload, stream=stream)
        if resp.status_code == 400 and "response_format" in resp.text.lower():
            payload.pop("response_format", None)
            resp = self._post(payload, stream=stream)
        return resp

    def call(self, system: str, user: str, max_tokens: int = 4096, **kwargs) -> dict:
        try:
            resp = self._post_chat(
                system, user, max_tokens, kwargs.get("temperature", 0.3)
            )

            if resp.status_code == 429:
                return {
                    'content': None,
                    'error': f'OpenAI-compatible rate limit (429) on {self.model}',
                    'rate_limited': True,
                    'retry_after': _retry_after_seconds(resp.headers.get('retry-after')),
                    'provider': self.name,
                }

            if resp.status_code != 200:
                return {
                    'content': None,
                    'error': f'OpenAI-compatible API error {resp.status_code}: {_error_message(resp)}',
                    'provider': self.name,
                }

            result = resp.json()
            choices = result.get("choices") or []
            if not choices:
                return {
                    'content': None,
                    'error': 'OpenAI-compatible API returned no choices',
                    'provider': self.name,
                }
            raw = _message_content(choices[0].get("message", {})).strip()
            parsed = json.loads(_strip_fences(raw))
            usage = result.get("usage", {}) or {}

            return {
                'content': parsed,
                'tokens_input': usage.get("prompt_tokens", 0),
                'tokens_output': usage.get("completion_tokens", 0),
                'error': None,
                'provider': self.name,
            }
        except requests.Timeout:
            return {'content': None, 'error': f'OpenAI-compatible API timeout ({self.timeout}s)', 'provider': self.name}
        except json.JSONDecodeError as e:
            return {'content': None, 'error': f'JSON parse error: {e}', 'provider': self.name}
        except Exception as e:
            return {'content': None, 'error': str(e), 'provider': self.name}

    def stream(self, system: str, user: str, max_tokens: int = 4096, **kwargs):
        """Stream text completions over SSE, like the Groq provider."""
        try:
            resp = self._post_chat(
                system, user, max_tokens, kwargs.get("temperature", 0.3), stream=True
            )

            if resp.status_code != 200:
                yield f"error: OpenAI-compatible API error {resp.status_code}: {_error_message(resp)}"
                return

            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode('utf-8') if isinstance(raw_line, bytes) else raw_line
                content = self._parse_stream_line(line)
                if content:
                    yield content

        except requests.Timeout:
            yield f"error: OpenAI-compatible API timeout ({self.timeout}s)"
        except Exception as e:
            yield f"error: {str(e)}"

    @staticmethod
    def _parse_stream_line(line: str):
        """One SSE line (or a whole non-streamed JSON body) to a text delta, or None."""
        line = line.strip()
        if line.startswith('data:'):
            line = line[5:].strip()
            if line == '[DONE]':
                return None
        elif not line.startswith('{'):
            return None
        try:
            chunk = json.loads(line)
        except json.JSONDecodeError:
            return None
        choices = chunk.get('choices') or []
        if not choices:
            return None
        choice = choices[0]
        delta = choice.get('delta') or {}
        if delta.get('content'):
            return delta['content']
        # Servers that ignore stream=true answer once with a full message.
        message = choice.get('message') or {}
        return _message_content(message) or None

    def health_check(self) -> bool:
        """Cheap check: GET /models if served, else a tiny chat ping."""
        try:
            resp = requests.get(self.models_url, headers=self._headers(), timeout=5)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        try:
            resp = requests.post(
                self.chat_url,
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 5,
                },
                headers=self._headers(),
                timeout=5,
            )
            return resp.status_code == 200
        except Exception:
            return False

    @property
    def name(self) -> str:
        return "openai-compatible"

    @property
    def cost_per_1k_input(self) -> float:
        return 0.0  # Self-hosted: no per-token bill from this provider.
