"""Pydantic contracts for scheme facts, chunks, and answers."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from src.common.config import is_citation_allowed, is_groww_scheme_url

SourceType = Literal["groww_page", "amc_page", "amfi", "sebi", "cams"]

# Kept for optional non-fetch metadata only. Not used as an ingest corpus.
SharedPurpose = Literal[
    "elss_lock_in",
    "statements_and_capital_gains",
    "refusal_education",
]

# Fact types for the Groww scheme answer index only (no process / ELSS / education chunks).
FactType = Literal[
    "expense_ratio",
    "exit_load",
    "min_sip",
    "min_lumpsum",
    "min_lumpsum_additional",
    "stamp_duty",
    "tax_implication",
    "scheme_summary",
    "benchmark",
    "riskometer",
    "lock_in",
    "investment_objective",
    "fund_managers",
    "aum",
    "nav",
    "holdings",
    "rta",
    "amc_contact",
    "other",
]

# A decimal point (0.76) is not a sentence boundary. A period after a number (1.5.) still is.
_SENTENCE_END = re.compile(r"[!?]|(?<!\d)\.(?!\d)|\.(?=\s|$)")
_URL_IN_TEXT = re.compile(r"https?://", re.IGNORECASE)


class PerformancePolicy(BaseModel):
    """Performance questions get this factsheet / portal link only. No return figures are ever quoted."""

    factsheet_url: HttpUrl
    quotes_numbers: Literal[False] = False

    @field_validator("factsheet_url")
    @classmethod
    def factsheet_is_official(cls, value: HttpUrl) -> HttpUrl:
        if not is_citation_allowed(str(value)):
            raise ValueError("factsheet_url is not an allowed official citation")
        return value


class SchemeSource(BaseModel):
    """One in-scope scheme. source_url is the Groww page that is scraped and cited."""

    scheme_id: str
    scheme_name: str
    amc: str
    category: str
    reference_url: HttpUrl
    source_url: HttpUrl | None = None
    source_type: SourceType
    allowed: bool
    gap: str | None = None
    performance: PerformancePolicy | None = None

    @model_validator(mode="after")
    def allowed_means_official(self) -> "SchemeSource":
        if self.allowed:
            if self.source_url is None:
                raise ValueError(f"{self.scheme_id}: allowed scheme needs a source_url")
            if not is_citation_allowed(str(self.source_url)):
                raise ValueError(f"{self.scheme_id}: source_url is not an allowed official citation")
        return self


class SharedDocument(BaseModel):
    """Optional non-fetch metadata for refusal education links. Not an ingest target."""

    document_id: str
    purpose: SharedPurpose
    title: str
    source_url: HttpUrl
    source_type: SourceType
    allowed: bool
    scheme_id: str | None = None

    @model_validator(mode="after")
    def allowed_means_official(self) -> "SharedDocument":
        if self.allowed and not is_citation_allowed(str(self.source_url)):
            raise ValueError(f"{self.document_id}: source_url is not an allowed official citation")
        return self


class SourceRegistry(BaseModel):
    """Ingest registry. Production registries list schemes only; shared_documents stays empty."""

    schemes: list[SchemeSource]
    shared_documents: list[SharedDocument] = Field(default_factory=list)

    @model_validator(mode="after")
    def ids_are_unique(self) -> "SourceRegistry":
        ids = [scheme.scheme_id for scheme in self.schemes]
        ids += [document.document_id for document in self.shared_documents]
        duplicates = sorted({item for item in ids if ids.count(item) > 1})
        if duplicates:
            raise ValueError(f"duplicate registry ids: {', '.join(duplicates)}")
        return self


class SchemeFacts(BaseModel):
    expense_ratio: str | None = None
    exit_load: str | None = None
    stamp_duty: str | None = None
    tax_implication: str | None = None
    min_sip: str | None = None
    min_lumpsum: str | None = None
    min_lumpsum_additional: str | None = None
    riskometer: str | None = None
    benchmark: str | None = None
    investment_objective: str | None = None
    fund_managers: str | None = None
    aum: str | None = None
    nav: str | None = None
    rta: str | None = None
    amc_contact: str | None = None
    # Unpublished on the current non-ELSS Groww pages; kept so the structured path can say so.
    lock_in: str | None = None


class SchemeRecord(BaseModel):
    scheme_id: str
    scheme_name: str
    amc: str
    category: str
    source_url: HttpUrl
    facts: SchemeFacts = Field(default_factory=SchemeFacts)
    last_updated: date
    fetched_at: datetime | None = None

    @field_validator("source_url")
    @classmethod
    def source_is_groww_scheme(cls, value: HttpUrl) -> HttpUrl:
        if not is_groww_scheme_url(str(value)):
            raise ValueError("source_url must be one of the ten Groww scheme URLs")
        return value


class ChunkRecord(BaseModel):
    """One indexed Groww scheme fact. Production index is scheme-only."""

    chunk_id: str
    document_id: str
    scheme_id: str | None = None
    scheme_name: str | None = None
    amc: str | None = None
    section: str
    fact_type: FactType
    source_url: HttpUrl
    source_type: SourceType | None = None
    kind: Literal["scheme"] = "scheme"
    purpose: SharedPurpose | None = None
    last_updated: date
    content: str
    embed_text: str

    @field_validator("source_url")
    @classmethod
    def source_is_official(cls, value: HttpUrl) -> HttpUrl:
        if not is_citation_allowed(str(value)):
            raise ValueError("source_url is not an allowed official citation")
        if not is_groww_scheme_url(str(value)):
            raise ValueError("chunk source_url must be one of the ten Groww scheme URLs")
        return value

    @field_validator("content", "embed_text")
    @classmethod
    def text_present(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("chunk text is empty")
        return value

    @model_validator(mode="after")
    def kind_matches_identity(self) -> "ChunkRecord":
        if self.kind != "scheme":
            raise ValueError("production chunks must be kind=scheme")
        if not self.scheme_id:
            raise ValueError("scheme chunk needs a scheme_id")
        if self.purpose is not None:
            raise ValueError("scheme chunks must not carry a shared purpose")
        return self


class Answer(BaseModel):
    """1–3 sentence body, exactly one official source_url, and a last-updated date."""

    body: str
    source_url: HttpUrl
    last_updated: date

    @field_validator("source_url")
    @classmethod
    def source_is_official(cls, value: HttpUrl) -> HttpUrl:
        if not is_citation_allowed(str(value)):
            raise ValueError("source_url is not an allowed official citation")
        return value

    @model_validator(mode="after")
    def body_contract(self) -> "Answer":
        text = self.body.strip()
        if _URL_IN_TEXT.search(text):
            raise ValueError("body must not contain a citation; put the single URL in source_url")
        count = sentence_count(text)
        if not 1 <= count <= 3:
            raise ValueError(f"body must be 1 to 3 sentences, got {count}")
        return self


def split_sentences(text: str) -> list[str]:
    """Split on the same boundaries `sentence_count` uses. Delimiters stay on the sentence."""
    stripped = text.strip()
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(stripped):
        segment = stripped[start : match.end()].strip()
        if segment.strip(".!? "):
            sentences.append(segment)
        start = match.end()
    tail = stripped[start:].strip()
    if tail.strip(".!? "):
        sentences.append(tail)
    return sentences


def truncate_sentences(text: str, limit: int) -> str:
    """Keep at most `limit` sentences, so `sentence_count` of the result is <= limit."""
    return " ".join(split_sentences(text)[:limit])


def sentence_count(text: str) -> int:
    parts = [part.strip() for part in _SENTENCE_END.split(text.strip()) if part.strip()]
    return len(parts)
