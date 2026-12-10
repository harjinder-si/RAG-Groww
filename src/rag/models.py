"""Small value types shared by the query pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

Intent = Literal[
    "factual_scheme",
    "advisory",
    "performance",
    "out_of_scope",
    "pii_sensitive",
]
CLASSIFIER_LABELS: tuple[str, ...] = (
    "factual_scheme",
    "advisory",
    "performance",
    "out_of_scope",
)

RetrievalMode = Literal["structured", "vector", "policy"]


@dataclass(frozen=True)
class EvidenceChunk:
    chunk_id: str
    fact_type: str
    content: str
    source_url: str
    last_updated: date
    scheme_id: str | None
    document_id: str


@dataclass(frozen=True)
class Evidence:
    """What the generator may use. `source_url` is the single citation for this evidence."""

    mode: Literal["structured", "vector"]
    source_url: str
    last_updated: date
    scheme_id: str | None = None
    scheme_name: str | None = None
    field: str | None = None
    # Structured value. None with `published=False` means the Groww page does not publish it.
    value: str | None = None
    published: bool = True
    chunks: tuple[EvidenceChunk, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """An answer body before validation, with the one URL and date it will be shown with."""

    body: str
    source_url: str
    last_updated: date
