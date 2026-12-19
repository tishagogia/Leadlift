"""LLM access for the agent: Gemini provider, record/replay cache, template fallback (P3.3).

Modes (env LEADLIFT_LLM_MODE, default "replay"):
  replay  only answers saved in data/llm_cache/ are used; a missing answer is an error.
          Tests and CI run like this: deterministic, offline, and they cost no Gemini quota.
  record  use the saved answer if there is one, otherwise call Gemini and save the answer.
  live    always call Gemini (nothing saved).
Cache key = sha256(model + prompt + schema): any change to the prompt is a new key.

Gemini request/response shape: verified in spike 7 (docs/decisions.md, 2026-12-17).
Free tier can answer 503 "high demand" for minutes, so: retry with Retry-After, then give up and
let the caller fall back (the lead never waits on the AI).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import httpx

CACHE_DIR = Path(__file__).resolve().parents[3] / "data" / "llm_cache"


class LLMError(Exception):
    pass


class CacheMiss(LLMError):
    pass


@dataclass
class LLMAnswer:
    text: str
    model: str
    prompt_hash: str
    from_cache: bool
    latency_s: float = 0.0


class LLM(Protocol):
    model: str

    def generate_json(self, prompt: str, schema: dict) -> LLMAnswer: ...


def prompt_hash(model: str, prompt: str, schema: dict) -> str:
    blob = json.dumps({"model": model, "prompt": prompt, "schema": schema}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


class GeminiProvider:
    URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
    API_REVISION = "2026-05-20"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        *,
        client: httpx.Client | None = None,
        max_retries: int = 3,
        max_wait_s: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not api_key:
            raise LLMError("GEMINI_API_KEY is empty")
        self.model = model
        self._key = api_key
        self._client = client or httpx.Client(timeout=60.0)
        self._max_retries, self._max_wait, self._sleep = max_retries, max_wait_s, sleep

    def generate_json(self, prompt: str, schema: dict) -> LLMAnswer:
        body = {
            "model": self.model,
            "input": prompt,
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
        }
        headers = {
            "x-goog-api-key": self._key,
            "Content-Type": "application/json",
            "Api-Revision": self.API_REVISION,
        }
        last = ""
        for attempt in range(self._max_retries + 1):
            start = time.perf_counter()
            try:
                resp = self._client.post(self.URL, headers=headers, json=body)
            except httpx.HTTPError as exc:
                last = f"network error {type(exc).__name__}"
                self._sleep(min(self._max_wait, 2.0 * 2**attempt))
                continue
            if resp.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {resp.status_code}"
                try:
                    wait = float(resp.headers.get("retry-after", ""))
                except ValueError:
                    wait = 2.0 * 2**attempt
                if attempt < self._max_retries:
                    self._sleep(min(self._max_wait, wait))
                continue
            if resp.status_code != 200:
                raise LLMError(f"Gemini HTTP {resp.status_code}")  # never echo the key
            data = resp.json()
            text = "".join(
                c.get("text", "")
                for step in data.get("steps", [])
                if step.get("type") == "model_output"
                for c in step.get("content", [])
                if c.get("type") == "text"
            )
            if not text:
                raise LLMError("Gemini answer had no text")
            return LLMAnswer(
                text,
                self.model,
                prompt_hash(self.model, prompt, schema),
                False,
                time.perf_counter() - start,
            )
        raise LLMError(f"Gemini unavailable after {self._max_retries + 1} tries ({last})")


class CachedLLM:
    """Record/replay wrapper. `inner` may be None in replay mode (no key needed)."""

    def __init__(
        self, inner: LLM | None, model: str, mode: str = "replay", cache_dir: Path = CACHE_DIR
    ):
        if mode not in ("replay", "record", "live"):
            raise ValueError(f"unknown LLM mode {mode!r}")
        if mode != "replay" and inner is None:
            raise LLMError(f"mode {mode!r} needs a real provider (GEMINI_API_KEY)")
        self.inner, self.model, self.mode, self.cache_dir = inner, model, mode, cache_dir
        self.calls = 0  # real provider calls, so we can see quota use

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def generate_json(self, prompt: str, schema: dict) -> LLMAnswer:
        key = prompt_hash(self.model, prompt, schema)
        path = self._path(key)
        if self.mode != "live" and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            return LLMAnswer(saved["text"], saved["model"], key, True)
        if self.mode == "replay":
            raise CacheMiss(f"no recorded answer for prompt {key[:12]} (run in record mode)")
        self.calls += 1
        answer = self.inner.generate_json(prompt, schema)
        if self.mode == "record":
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "model": answer.model,
                        "prompt_hash": key,
                        "text": answer.text,
                        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    },
                    indent=1,
                )
                + "\n",
                encoding="utf-8",
            )
        return answer


def default_llm(api_key: str = "", model: str = "gemini-3.5-flash-lite") -> CachedLLM:
    mode = os.environ.get("LEADLIFT_LLM_MODE", "replay")
    inner = GeminiProvider(api_key, model) if mode != "replay" and api_key else None
    return CachedLLM(inner, model, mode)
