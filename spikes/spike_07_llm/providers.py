"""Thin LLM provider interface (spike 7, throwaway).

One method: generate_json(prompt, schema) -> LLMResult. Each provider turns
that into its own HTTP call with httpx. Nothing here validates the answer;
the caller does that with Pydantic.

Status of each provider (2026-12-17):
- Gemini: Interactions API, request shape from
  https://aistudio.google.com/docs/structured-output ; response shape seen in
  a live probe call (steps[].type == "model_output" -> content[].text). VERIFIED.
- Groq: OpenAI-compatible chat completions with response_format json_schema.
  From memory, not checked against docs, no key, never run live. UNVERIFIED.
- Ollama: local /api/chat with "format": <schema>. From memory, never run
  live (no model downloaded). UNVERIFIED.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass
class LLMResult:
    provider: str
    model: str
    status: int | None          # HTTP status, None if the request never got an answer
    latency_s: float
    text: str | None            # raw text the model returned (should be JSON)
    error: str | None = None    # short error message, never contains the key
    retry_after_s: float | None = None


class LLMProvider(Protocol):
    name: str
    model: str

    def generate_json(self, prompt: str, schema: dict) -> LLMResult: ...


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _error_message(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
        if isinstance(err, dict):
            return str(err.get("message") or err.get("code") or err)[:300]
        return str(err)[:300]
    except ValueError:
        return resp.text[:300]


class _HTTPProvider:
    name = "base"

    def __init__(self, model: str, client: httpx.Client | None = None, timeout: float = 60.0):
        self.model = model
        self._client = client or httpx.Client(timeout=timeout)

    # subclasses fill these in
    def _request(self, prompt: str, schema: dict) -> tuple[str, dict, dict]:
        raise NotImplementedError

    def _extract_text(self, data: dict) -> str | None:
        raise NotImplementedError

    def generate_json(self, prompt: str, schema: dict) -> LLMResult:
        url, headers, body = self._request(prompt, schema)
        start = time.perf_counter()
        try:
            resp = self._client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            return LLMResult(self.name, self.model, None, time.perf_counter() - start,
                             None, f"network error: {type(exc).__name__}")
        latency = time.perf_counter() - start
        if resp.status_code != 200:
            return LLMResult(self.name, self.model, resp.status_code, latency, None,
                             _error_message(resp), _retry_after(resp))
        try:
            text = self._extract_text(resp.json())
        except (ValueError, KeyError, IndexError, TypeError):
            text = None
        error = None if text else "no text in response"
        return LLMResult(self.name, self.model, 200, latency, text, error)


class GeminiProvider(_HTTPProvider):
    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
    API_REVISION = "2026-05-20"

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite", **kw):
        super().__init__(model, **kw)
        self._key = api_key

    def _request(self, prompt, schema):
        headers = {"x-goog-api-key": self._key, "Content-Type": "application/json",
                   "Api-Revision": self.API_REVISION}
        body = {"model": self.model, "input": prompt,
                "response_format": {"type": "text", "mime_type": "application/json",
                                    "schema": schema}}
        return self.URL, headers, body

    def _extract_text(self, data):
        parts = [c.get("text", "")
                 for step in data.get("steps", []) if step.get("type") == "model_output"
                 for c in step.get("content", []) if c.get("type") == "text"]
        return "".join(parts) or None


class GroqProvider(_HTTPProvider):
    """UNVERIFIED: request shape from memory; check Groq docs before using live."""
    name = "groq"
    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, **kw):
        super().__init__(model, **kw)
        self._key = api_key

    def _request(self, prompt, schema):
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        body = {"model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "follow_up_proposal", "schema": schema}}}
        return self.URL, headers, body

    def _extract_text(self, data):
        return data["choices"][0]["message"]["content"]


class OllamaProvider(_HTTPProvider):
    """UNVERIFIED: request shape from memory; local only, no key."""
    name = "ollama"

    def __init__(self, model: str, base_url: str = "http://localhost:11434", **kw):
        super().__init__(model, **kw)
        self._url = base_url.rstrip("/") + "/api/chat"

    def _request(self, prompt, schema):
        body = {"model": self.model, "stream": False, "format": schema,
                "messages": [{"role": "user", "content": prompt}]}
        return self._url, {"Content-Type": "application/json"}, body

    def _extract_text(self, data):
        return data["message"]["content"]


def make_provider(name: str, model: str | None = None) -> LLMProvider:
    """Build a provider from environment variables (keys never printed)."""
    if name == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set (put it in .env). Stopping.")
        return GeminiProvider(key, model or "gemini-3.5-flash-lite")
    if name == "groq":
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key or not model:
            raise SystemExit("Groq needs GROQ_API_KEY and --model. Stopping.")
        return GroqProvider(key, model)
    if name == "ollama":
        if not model:
            raise SystemExit("Ollama needs --model (a model you have pulled). Stopping.")
        return OllamaProvider(model)
    raise SystemExit(f"unknown provider {name!r} (use gemini, groq or ollama)")
