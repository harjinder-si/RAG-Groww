"""Load config.yaml and apply environment overrides. No network and no model calls."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

from src.common.constants import (
    DENIED_CITATION_HOSTS,
    FACTSHEET_URLS,
    REFUSAL_EDUCATION_URLS,
    SCHEME_SOURCE_URLS,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.yaml"


class Settings(BaseModel):
    raw_dir: Path
    processed_dir: Path
    structured_dir: Path
    vectorstore_dir: Path
    # Production config uses atomic fact chunks of at most 180 words (see config.yaml).
    # The validator only enforces sane ordering and an upper bound.
    chunk_min_tokens: int = Field(ge=1, le=800)
    chunk_max_tokens: int = Field(ge=1, le=800)
    chunk_soft_max_tokens: int = Field(default=350, ge=1)
    chunk_overlap_tokens: int = Field(default=40, ge=0)
    top_k: int = Field(ge=3, le=5)
    strict_structured_only: bool
    llm_model: str
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str | None = None
    llm_max_tokens_answer: int = Field(default=96, ge=8, le=512)
    llm_max_tokens_classify: int = Field(default=8, ge=1, le=32)
    llm_reasoning_effort: str = "low"
    embedding_model: str
    citation_allowlist: list[str]

    @field_validator("citation_allowlist")
    @classmethod
    def allowlist_is_official_hosts(cls, hosts: list[str]) -> list[str]:
        cleaned: list[str] = []
        for host in hosts:
            normalized = host.strip().lower().rstrip(".")
            if normalized.startswith("www."):
                normalized = normalized[4:]
            if "://" in normalized or "/" in normalized:
                raise ValueError(f"citation allowlist entries must be hosts, not URLs: {host}")
            if not normalized:
                raise ValueError("citation allowlist contains an empty host")
            if _host_matches(normalized, DENIED_CITATION_HOSTS):
                raise ValueError(f"{host} cannot be a citation host")
            cleaned.append(normalized)
        if not cleaned:
            raise ValueError("citation allowlist is empty")
        return cleaned

    @model_validator(mode="after")
    def chunk_bounds(self) -> "Settings":
        if self.chunk_min_tokens > self.chunk_max_tokens:
            raise ValueError("chunk_min_tokens cannot exceed chunk_max_tokens")
        if self.chunk_overlap_tokens >= self.chunk_soft_max_tokens:
            raise ValueError("chunk_overlap_tokens must be smaller than chunk_soft_max_tokens")
        return self


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read YAML, then let LLM_* / EMBEDDING_MODEL / TOP_K env vars override it."""
    load_dotenv(ROOT / ".env", override=False)
    env = os.environ if environ is None else {**os.environ, **environ}

    with CONFIG_PATH.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)

    paths = raw["paths"]
    llm = raw.get("llm") or {}
    top_k_raw = env.get("TOP_K")
    top_k = int(top_k_raw) if top_k_raw else int(raw["top_k"])
    # Prefer LLM_API_KEY; GROQ_API_KEY is accepted for Groq console keys.
    api_key = env.get("LLM_API_KEY") or env.get("GROQ_API_KEY") or None
    if api_key is not None and not str(api_key).strip():
        api_key = None

    return Settings(
        raw_dir=_resolve(paths["raw"]),
        processed_dir=_resolve(paths["processed"]),
        structured_dir=_resolve(paths["structured"]),
        vectorstore_dir=_resolve(paths["vectorstore"]),
        chunk_min_tokens=int(raw["chunk"]["min_tokens"]),
        chunk_max_tokens=int(raw["chunk"]["max_tokens"]),
        chunk_soft_max_tokens=int(raw["chunk"].get("soft_max_tokens", 350)),
        chunk_overlap_tokens=int(raw["chunk"].get("overlap_tokens", 40)),
        top_k=top_k,
        strict_structured_only=bool(raw["strict_structured_only"]),
        llm_model=env.get("LLM_MODEL") or str(llm.get("model", "openai/gpt-oss-120b")),
        llm_base_url=(
            env.get("LLM_BASE_URL")
            or str(llm.get("base_url", "https://api.groq.com/openai/v1"))
        ).rstrip("/"),
        llm_api_key=api_key,
        llm_max_tokens_answer=int(env.get("LLM_MAX_TOKENS_ANSWER") or llm.get("max_tokens_answer", 96)),
        llm_max_tokens_classify=int(
            env.get("LLM_MAX_TOKENS_CLASSIFY") or llm.get("max_tokens_classify", 8)
        ),
        llm_reasoning_effort=str(
            env.get("LLM_REASONING_EFFORT") or llm.get("reasoning_effort", "low")
        ).strip().lower(),
        embedding_model=env.get("EMBEDDING_MODEL") or raw["embedding"]["model"],
        citation_allowlist=list(raw["citation_allowlist"]),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def canonical_citation_url(url: str) -> str | None:
    """Host without www, https, no trailing slash except for a bare origin."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    host = parsed.hostname.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return f"https://{host}{path}"


_SCHEME_CANONICAL = frozenset(
    canonical for url in SCHEME_SOURCE_URLS if (canonical := canonical_citation_url(url))
)
_REFUSAL_CANONICAL = frozenset(
    canonical for url in REFUSAL_EDUCATION_URLS if (canonical := canonical_citation_url(url))
)
_FACTSHEET_CANONICAL = frozenset(
    canonical for url in FACTSHEET_URLS if (canonical := canonical_citation_url(url))
)


def is_groww_scheme_url(url: str) -> bool:
    """True only for the ten in-scope Groww scheme pages."""
    canonical = canonical_citation_url(url)
    return canonical in _SCHEME_CANONICAL


def is_fetch_target(url: str) -> bool:
    """True only for the ten Groww scheme pages.

    AMFI / SEBI / CAMS refusal links, factsheets, and AMC scheme pages are not fetch targets.
    """
    canonical = canonical_citation_url(url)
    return canonical in _SCHEME_CANONICAL


def is_refusal_link(url: str) -> bool:
    """True for configured AMFI / SEBI / CAMS education redirects."""
    canonical = canonical_citation_url(url)
    return canonical in _REFUSAL_CANONICAL


def is_citation_allowed(url: str, settings: Settings | None = None) -> bool:
    """Groww scheme facts, refusal education links, and performance factsheet / AMC portal URLs."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    active = settings if settings is not None else get_settings()
    canonical = canonical_citation_url(url)
    if _host_matches(host, ("groww.in",)):
        if not _host_matches("groww.in", active.citation_allowlist):
            return False
        return canonical in _SCHEME_CANONICAL
    if canonical in _FACTSHEET_CANONICAL or canonical in _REFUSAL_CANONICAL:
        return True
    if _host_matches(host, DENIED_CITATION_HOSTS):
        return False
    return _host_matches(host, active.citation_allowlist)


def _host_matches(host: str, suffixes: tuple[str, ...] | list[str]) -> bool:
    for suffix in suffixes:
        if host == suffix or host.endswith("." + suffix):
            return True
    return False


def _resolve(relative: str) -> Path:
    path = Path(relative)
    if not path.is_absolute():
        path = ROOT / path
    return path
