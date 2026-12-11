"""Lightweight parsed-document models for chunk/extract/embed (no HTML/PDF deps)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from src.common.schemas import SourceType

SectionName = Literal[
    "fees",
    "risk",
    "benchmark",
    "tax",
    "objective",
    "managers",
    "aum_nav",
    "holdings",
    "contacts",
    "how_to",
    "lock_in",
]


class ParsedSection(BaseModel):
    name: SectionName
    content: str


class ParsedDocument(BaseModel):
    document_id: str
    kind: Literal["scheme", "shared"]
    scheme_id: str | None = None
    scheme_name: str | None = None
    amc: str | None = None
    purpose: str | None = None
    source_url: str
    source_type: SourceType | None = None
    fetched_at: str | None = None
    sections: list[ParsedSection] = Field(default_factory=list)
    gap: str | None = None
