"""Hybrid retrieval: structured facts first, exact chunk lookup, then filtered vector search.

Hard rules (implementation plan §2.4):
- Always resolve `scheme_id` before any Chroma read; never search the whole collection.
- Never retrieve AMFI / SEBI / ELSS process chunks (they are not in the Groww-only index).
- Prefer SchemeFacts scalars; holdings use metadata get; cosine only for descriptive overview.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.api.types import EmbeddingFunction

from src.common.config import Settings, get_settings
from src.common.schemas import SchemeRecord, SourceRegistry
from src.rag.fields import CHUNK_ONLY_FIELDS, STRUCTURED_FIELDS, resolve_field
from src.rag.models import Evidence, EvidenceChunk, Intent
from src.rag.resolver import SchemeResolver

REGISTRY_NAME = "source_registry.json"
FACTS_NAME = "scheme_facts.json"
INGEST_MANIFEST_NAME = "ingest_manifest.json"


class Retriever:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        registry: SourceRegistry | None = None,
        facts: list[dict[str, Any]] | None = None,
        manifest: list[dict[str, Any]] | None = None,
        collection: Collection | None = None,
        embedding_function: EmbeddingFunction | None = None,
        client: ClientAPI | None = None,
    ) -> None:
        self.settings = settings if settings is not None else get_settings()
        structured = self.settings.structured_dir
        self.registry = registry or SourceRegistry.model_validate(_read_json(structured / REGISTRY_NAME))
        raw_facts = facts if facts is not None else _read_json(structured / FACTS_NAME)
        self._manifest = manifest if manifest is not None else _read_json(structured / INGEST_MANIFEST_NAME)
        self._collection = collection
        self._embedding_function = embedding_function
        self._client = client

        self.resolver = SchemeResolver(self.registry.schemes)
        self._registry_urls = {s.scheme_id: str(s.source_url) for s in self.registry.schemes}
        self._records: dict[str, SchemeRecord] = {}
        self._missing: dict[str, set[str]] = {}
        for row in raw_facts:
            record = SchemeRecord.model_validate(row)
            if self._registry_urls.get(record.scheme_id) != str(record.source_url):
                raise ValueError(f"{record.scheme_id}: scheme_facts source_url differs from the registry")
            self._records[record.scheme_id] = record
            self._missing[record.scheme_id] = set(row.get("missing_fields") or [])

    # ---- lookups the orchestrator needs -------------------------------------------------

    def scheme_name(self, scheme_id: str) -> str:
        return self.resolver.scheme_name(scheme_id)

    def last_updated(self, scheme_id: str) -> date:
        return self._records[scheme_id].last_updated

    def latest_update(self) -> date:
        dates = [date.fromisoformat(str(row["last_updated"])) for row in self._manifest if row.get("last_updated")]
        dates += [record.last_updated for record in self._records.values()]
        return max(dates)

    def factsheet_url(self, scheme_id: str) -> str | None:
        for scheme in self.registry.schemes:
            if scheme.scheme_id == scheme_id and scheme.performance is not None:
                return str(scheme.performance.factsheet_url)
        return None

    # ---- retrieval ----------------------------------------------------------------------

    def retrieve(self, question: str, intent: Intent) -> Evidence | None:
        """Evidence for a factual scheme question, or None when it is out of corpus.

        Decision tree (§2.4):
          resolve scheme (0 / 2+ → None)
          → structured field present/missing
          → holdings exact metadata get
          → descriptive filtered vector (prefer scheme_summary)
        """
        if intent != "factual_scheme":
            return None
        scheme_id = self.resolver.resolve(question).single
        if scheme_id is None:
            return None

        field = resolve_field(question)
        if field in STRUCTURED_FIELDS:
            return self._structured(scheme_id, field)
        if field in CHUNK_ONLY_FIELDS:
            return self._exact_chunk(scheme_id, field)
        if self.settings.strict_structured_only:
            return None
        return self._descriptive(scheme_id, question)

    def _structured(self, scheme_id: str, field: str) -> Evidence:
        """Scalar from scheme_facts. No embedder call; missing stays unpublished (no vector neighbour)."""
        record = self._records[scheme_id]
        value = getattr(record.facts, field)
        missing = field in self._missing[scheme_id]
        return Evidence(
            mode="structured",
            source_url=str(record.source_url),
            last_updated=record.last_updated,
            scheme_id=scheme_id,
            scheme_name=record.scheme_name,
            field=field,
            value=value,
            published=value is not None and not missing,
        )

    def _exact_chunk(self, scheme_id: str, field: str) -> Evidence:
        """Metadata get on scheme_id ∧ fact_type. Skip cosine — holdings can lose to benchmark."""
        record = self._records[scheme_id]
        found = self._get_collection().get(
            where={"$and": [{"scheme_id": scheme_id}, {"fact_type": field}]},
            include=["metadatas"],
        )
        ids = found.get("ids") or []
        chunks = tuple(_to_chunk(ids[i], (found["metadatas"] or [])[i]) for i in range(len(ids)))
        return Evidence(
            mode="vector",
            source_url=str(record.source_url),
            last_updated=record.last_updated,
            scheme_id=scheme_id,
            scheme_name=record.scheme_name,
            field=field,
            value=chunks[0].content if chunks else None,
            published=bool(chunks),
            chunks=chunks[:1],
        )

    def _descriptive(self, scheme_id: str, question: str) -> Evidence | None:
        """Filtered cosine under scheme_id; prefer scheme_summary, then same-scheme top_k."""
        chunks = self._search(question, scheme_id)
        summary_id = f"{scheme_id}__scheme_summary"
        if not any(chunk.chunk_id == summary_id for chunk in chunks):
            found = self._get_collection().get(ids=[summary_id], include=["metadatas"])
            if found.get("ids"):
                summary = _to_chunk(found["ids"][0], found["metadatas"][0])
                chunks = [summary, *chunks]
        else:
            chunks = sorted(chunks, key=lambda c: c.chunk_id != summary_id)
        # Drop any accidental cross-scheme / non-Groww hits (should already be filtered).
        record = self._records[scheme_id]
        groww_url = str(record.source_url)
        chunks = [c for c in chunks if c.scheme_id == scheme_id and c.source_url == groww_url]
        if not chunks:
            return None
        return Evidence(
            mode="vector",
            source_url=groww_url,
            last_updated=chunks[0].last_updated,
            scheme_id=scheme_id,
            scheme_name=record.scheme_name,
            chunks=tuple(chunks),
        )

    def _search(self, question: str, scheme_id: str) -> list[EvidenceChunk]:
        """Top-k hits for one scheme only. Never searches the whole collection unfiltered."""
        if not scheme_id:
            raise ValueError("scheme_id is required; unfiltered collection search is not allowed")
        result = self._get_collection().query(
            query_texts=[question],
            n_results=self.settings.top_k,
            where={"scheme_id": scheme_id},
            include=["metadatas", "distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        return [_to_chunk(chunk_id, metadatas[i]) for i, chunk_id in enumerate(ids)]

    def _get_collection(self) -> Collection:
        if self._collection is None:
            from src.ingestion.embed_index import get_collection

            self._collection = get_collection(
                settings=self.settings,
                embedding_function=self._embedding_function,
                create_if_missing=False,
                client=self._client,
            )
        return self._collection


def _to_chunk(chunk_id: str, meta: dict[str, Any]) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=chunk_id,
        fact_type=str(meta["fact_type"]),
        content=str(meta["content"]),
        source_url=str(meta["source_url"]),
        last_updated=date.fromisoformat(str(meta["last_updated"])),
        scheme_id=str(meta.get("scheme_id") or "") or None,
        document_id=str(meta["document_id"]),
    )


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise FileNotFoundError(f"missing {path.name}; run the ingestion pipeline first")
    return json.loads(path.read_text(encoding="utf-8"))
