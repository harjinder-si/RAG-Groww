"""LLM access behind a tiny interface. Tests inject a fake. No key means no client.

Default provider is Groq (`openai/gpt-oss-120b`) with tight completion caps so RAG
calls stay inside free-tier RPM/TPM/TPD limits. Most factual answers never call this.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

import httpx

from src.common.config import ROOT, Settings

PROMPTS_DIR = ROOT / "prompts"
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_ANSWER_MAX_TOKENS = 96
DEFAULT_CLASSIFY_MAX_TOKENS = 8


class LLMClient(Protocol):
    def complete(self, system: str, user: str, *, max_tokens: int | None = None) -> str:
        """Return the model text. Always called with temperature 0."""


class LLMError(RuntimeError):
    pass


class OpenAICompatibleClient:
    """Chat-completions client (OpenAI-compatible / Groq). `temperature` is fixed at 0."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str | None = None,
        max_tokens: int = DEFAULT_ANSWER_MAX_TOKENS,
        reasoning_effort: str | None = "low",
        timeout: float = 30.0,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._max_tokens = max_tokens
        self.classify_max_tokens = DEFAULT_CLASSIFY_MAX_TOKENS
        self._reasoning_effort = reasoning_effort
        self._timeout = timeout
        self._is_groq = "groq.com" in self._base_url.lower()

    def complete(self, system: str, user: str, *, max_tokens: int | None = None) -> str:
        tokens = self._max_tokens if max_tokens is None else max_tokens
        payload: dict[str, object] = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        # Groq gpt-oss prefers max_completion_tokens; keep reasoning low to save TPM/TPD.
        if self._is_groq:
            payload["max_completion_tokens"] = tokens
            if self._reasoning_effort:
                payload["reasoning_effort"] = self._reasoning_effort
        else:
            payload["max_tokens"] = tokens

        try:
            response = httpx.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
                timeout=self._timeout,
            )
            response.raise_for_status()
            return str(response.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            # Do not chain the request: headers and body must not reach logs.
            raise LLMError(type(exc).__name__) from None


def build_llm_client(settings: Settings) -> LLMClient | None:
    if not settings.llm_api_key:
        return None
    client = OpenAICompatibleClient(
        settings.llm_api_key,
        settings.llm_model,
        base_url=settings.llm_base_url,
        max_tokens=settings.llm_max_tokens_answer,
        reasoning_effort=settings.llm_reasoning_effort,
    )
    client.classify_max_tokens = settings.llm_max_tokens_classify
    return client


_prompt_cache: dict[str, str] = {}


def load_prompt(name: str, prompts_dir: Path | None = None) -> str:
    directory = prompts_dir or PROMPTS_DIR
    key = f"{directory}/{name}"
    if key not in _prompt_cache:
        _prompt_cache[key] = (directory / name).read_text(encoding="utf-8-sig").strip()
    return _prompt_cache[key]
