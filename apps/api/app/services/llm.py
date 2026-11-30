"""LLM providers behind one interface: send a system + user prompt, get JSON matching a schema.

Provider is chosen with LLM_PROVIDER (gemini | anthropic | ollama).
"""

import json
import logging
import random
import re
import time
from functools import lru_cache
from typing import Protocol

import httpx

from ..core.config import get_settings

log = logging.getLogger("iclipper.llm")


class LLMError(Exception):
    """Non-retryable provider failure with a user-facing message."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class Provider(Protocol):
    name: str

    def complete_json(self, system: str, prompt: str, schema: dict, *, max_tokens: int = 16000) -> dict: ...


def _parse(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError(f"The AI returned invalid JSON: {e}", retryable=True) from e


def _backoff(attempt: int, hint: float | None = None) -> None:
    time.sleep(min(90.0, hint if hint else (2**attempt) * 2 + random.random() * 2))


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, fallback_model: str):
        from google import genai

        self.client = genai.Client(api_key=api_key, http_options={"timeout": 300_000})
        self.models = [m for m in (model, fallback_model) if m]

    def complete_json(self, system: str, prompt: str, schema: dict, *, max_tokens: int = 16000) -> dict:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            max_output_tokens=max_tokens,
        )
        last: Exception | None = None
        candidates = [m for m in self.models if _SIDELINED.get(m, 0) < time.monotonic()] or self.models[-1:]
        for model in candidates:
            for attempt in range(3):
                try:
                    r = self.client.models.generate_content(model=model, contents=prompt, config=config)
                    if not r.text:
                        reason = getattr((r.candidates or [None])[0], "finish_reason", None)
                        raise LLMError(f"Gemini returned no text (finish reason: {reason}).", retryable=True)
                    return _parse(r.text)
                except errors.APIError as e:
                    last = e
                    code = getattr(e, "code", 0) or 0
                    msg = str(e)
                    if code in (401, 403) or "API key" in msg and code == 400:
                        raise LLMError("Gemini rejected the API key. Check GEMINI_API_KEY in apps/api/.env.") from e
                    if code == 404:
                        _sideline(model, 24 * 3600, "model not found")
                        break
                    if code == 429:
                        # Gemini reports per-minute and per-day limits with the same wording;
                        # the quota id tells them apart. Wait out a per-minute limit once,
                        # otherwise (daily or zero free quota) switch models right away.
                        if "PerMinute" in msg and attempt == 0:
                            _backoff(attempt, _retry_delay(msg))
                            continue
                        _sideline(model, 3600, "quota exhausted")
                        break
                    if code >= 500:
                        if attempt < 2:
                            _backoff(attempt)
                            continue
                        _sideline(model, 120, f"unavailable ({code})")
                        break
                    raise LLMError(f"Gemini error {code}: {msg[:300]}") from e
                except LLMError as e:
                    last = e
                    if not e.retryable or attempt == 2:
                        raise
                    _backoff(attempt)
                except httpx.HTTPError as e:
                    last = e
                    _backoff(attempt)
        raise LLMError(f"Gemini is unavailable right now (rate limit or quota). Last error: {str(last)[:200]}", retryable=True)


# Models that recently failed with quota/overload errors, skipped until the given monotonic time
# so every later call in the session goes straight to the working model.
_SIDELINED: dict[str, float] = {}


def _sideline(model: str, seconds: float, why: str) -> None:
    log.warning("gemini %s %s; using the fallback model for %.0f min", model, why, seconds / 60)
    _SIDELINED[model] = time.monotonic() + seconds


def _retry_delay(msg: str) -> float:
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", msg)
    return min(60.0, float(m.group(1)) + 1) if m else 15.0


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key, max_retries=4, timeout=600)
        self.model = model

    def complete_json(self, system: str, prompt: str, schema: dict, *, max_tokens: int = 16000) -> dict:
        a = self.anthropic
        try:
            # Server-side fallback reroutes a safety refusal to another model instead of failing.
            r = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"format": {"type": "json_schema", "schema": schema}, "effort": "medium"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except a.AuthenticationError as e:
            raise LLMError("Anthropic rejected the API key. Check ANTHROPIC_API_KEY in apps/api/.env.") from e
        except a.NotFoundError as e:
            raise LLMError(f"Anthropic model '{self.model}' not found. Check ANTHROPIC_MODEL.") from e
        except a.RateLimitError as e:
            raise LLMError("Anthropic rate limit reached. Try again shortly.", retryable=True) from e
        except a.APIStatusError as e:
            raise LLMError(f"Anthropic error {e.status_code}: {str(e)[:300]}", retryable=e.status_code >= 500) from e
        except a.APIConnectionError as e:
            raise LLMError("Couldn't reach the Anthropic API.", retryable=True) from e
        if r.stop_reason == "refusal":
            raise LLMError("Claude declined to analyze this content.")
        if r.stop_reason == "max_tokens":
            raise LLMError("The AI response was cut off (max tokens).", retryable=True)
        text = next((b.text for b in r.content if b.type == "text"), "")
        return _parse(text)


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str, model: str):
        self.url, self.model = url.rstrip("/"), model

    def complete_json(self, system: str, prompt: str, schema: dict, *, max_tokens: int = 16000) -> dict:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "format": schema,
            "stream": False,
            "options": {"num_ctx": 32768, "num_predict": max_tokens},
        }
        for attempt in range(3):
            try:
                r = httpx.post(f"{self.url}/api/chat", json=body, timeout=900)
            except httpx.ConnectError as e:
                raise LLMError(f"Ollama isn't running at {self.url}. Start it or change LLM_PROVIDER.") from e
            except httpx.HTTPError:
                _backoff(attempt)
                continue
            if r.status_code == 404:
                raise LLMError(f"Ollama model '{self.model}' isn't installed. Run: ollama pull {self.model}")
            if r.status_code >= 400:
                raise LLMError(f"Ollama error {r.status_code}: {r.text[:200]}")
            return _parse(r.json().get("message", {}).get("content", ""))
        raise LLMError("Ollama didn't respond.", retryable=True)


def configured() -> tuple[bool, str]:
    """(ready, description) for the active provider, for the Settings page."""
    s = get_settings()
    if s.llm_provider == "gemini":
        return bool(s.gemini_api_key), f"Gemini · {s.gemini_model}"
    if s.llm_provider == "anthropic":
        return bool(s.anthropic_api_key), f"Claude · {s.anthropic_model}"
    if s.llm_provider == "ollama":
        return True, f"Ollama · {s.ollama_model} (local)"
    return False, f"Unknown provider '{s.llm_provider}'"


@lru_cache
def get_provider() -> Provider:
    s = get_settings()
    if s.llm_provider == "gemini":
        if not s.gemini_api_key:
            raise LLMError("Add GEMINI_API_KEY to apps/api/.env (free key: aistudio.google.com → Get API key), then restart the API.")
        return GeminiProvider(s.gemini_api_key, s.gemini_model, s.gemini_fallback_model)
    if s.llm_provider == "anthropic":
        if not s.anthropic_api_key:
            raise LLMError("Add ANTHROPIC_API_KEY to apps/api/.env, then restart the API.")
        return AnthropicProvider(s.anthropic_api_key, s.anthropic_model)
    if s.llm_provider == "ollama":
        return OllamaProvider(s.ollama_url, s.ollama_model)
    raise LLMError(f"Unknown LLM_PROVIDER '{s.llm_provider}'. Use gemini, anthropic or ollama.")
