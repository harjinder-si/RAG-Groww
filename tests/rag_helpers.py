"""Shared fixtures for the Phase 2 tests. Offline: no model download and no paid LLM."""

from __future__ import annotations

from functools import lru_cache

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from src.common.config import get_settings
from src.ingestion.embed_index import add_chunks, load_chunks, replace_collection
from src.rag.orchestrator import Orchestrator
from src.rag.retriever import Retriever

HDFC_MID = "hdfc-mid-cap-fund-direct-growth"
HDFC_LARGE = "hdfc-large-cap-fund-direct-growth"
ICICI_SILVER = "icici-prudential-silver-etf-fof-direct-growth"
ICICI_FLEXI = "icici-prudential-flexi-cap-fund-direct-growth"


def groww_url(scheme_id: str) -> str:
    return f"https://groww.in/mutual-funds/{scheme_id}"


class FakeEmbeddingFunction(EmbeddingFunction):
    """Deterministic bag-of-words hashing vectors."""

    dim = 256

    def name(self) -> str:
        return "fake-hash"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> "FakeEmbeddingFunction":
        return FakeEmbeddingFunction()

    def __call__(self, input: Documents) -> Embeddings:
        vectors: Embeddings = []
        for text in input:
            vals = [0.0] * self.dim
            for word in "".join(c if c.isalnum() else " " for c in text.lower()).split():
                vals[sum(ord(c) * (i + 1) for i, c in enumerate(word)) % self.dim] += 1.0
            vectors.append(vals)
        return vectors


class FakeLLM:
    """Returns queued replies and records every call."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, *, max_tokens: int | None = None) -> str:
        self.calls.append((system, user))
        return self.replies.pop(0) if self.replies else ""


@lru_cache(maxsize=1)
def build_retriever() -> Retriever:
    settings = get_settings()
    client = chromadb.EphemeralClient()
    embedding = FakeEmbeddingFunction()
    # A private name: the in-process Chroma client is shared with the Phase 1 embed tests,
    # which replace the default collection.
    collection = replace_collection(client, embedding_function=embedding, name="phase2_test_chunks")
    add_chunks(collection, load_chunks(settings.structured_dir))
    return Retriever(settings, collection=collection)


def build_orchestrator(llm: object = None) -> Orchestrator:
    return Orchestrator(retriever=build_retriever(), llm=llm)
