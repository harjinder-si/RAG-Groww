"""Embed processed chunks into Chroma and write ingest_manifest.json.

Re-running replaces the collection (stable chunk_ids, no duplicates).
Command: python -m src.ingestion.embed_index
"""

from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.api.types import EmbeddingFunction
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

from src.common.config import (
    Settings,
    get_settings,
    is_citation_allowed,
    is_groww_scheme_url,
)
from src.common.constants import AMC_NO_FETCH_HOSTS
from src.common.schemas import ChunkRecord
from src.ingestion.chunk import CHUNKS_NAME, load_processed_documents
from src.ingestion.documents import ParsedDocument
from src.ingestion.extract_facts import FACTS_NAME

INGEST_MANIFEST_NAME = "ingest_manifest.json"
COLLECTION_NAME = "mf_official_chunks"


def normalize_embedding_model_name(model: str) -> str:
    """Map config names like sentence-transformers/all-MiniLM-L6-v2 to the Hub id."""
    name = model.strip()
    prefix = "sentence-transformers/"
    if name.startswith(prefix):
        return name[len(prefix) :]
    return name


def load_chunks(structured_dir: Path) -> list[ChunkRecord]:
    """Load scheme chunks only. Shared / process rows from older corpora are skipped."""
    path = structured_dir / CHUNKS_NAME
    if not path.is_file():
        raise FileNotFoundError(f"missing chunks file: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    chunks: list[ChunkRecord] = []
    for item in payload:
        if item.get("kind") != "scheme":
            continue
        chunks.append(ChunkRecord.model_validate(item))
    return chunks


def load_scheme_facts(structured_dir: Path) -> dict[str, dict[str, Any]]:
    path = structured_dir / FACTS_NAME
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {row["scheme_id"]: row for row in rows}


def chunk_to_metadata(chunk: ChunkRecord) -> dict[str, str]:
    """Chroma metadata values must be non-null scalars."""
    return {
        "document_id": chunk.document_id,
        "scheme_id": chunk.scheme_id or "",
        "scheme_name": chunk.scheme_name or "",
        "amc": chunk.amc or "",
        "section": chunk.section,
        "fact_type": chunk.fact_type,
        "source_url": str(chunk.source_url),
        "source_type": chunk.source_type or "",
        "kind": chunk.kind,
        "purpose": chunk.purpose or "",
        "last_updated": chunk.last_updated.isoformat(),
        "content": chunk.content,
    }


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def assert_chunks_citation_safe(chunks: Sequence[ChunkRecord], settings: Settings) -> None:
    """Fail the job before anything is embedded.

    Production chunks are Groww scheme pages only (one of the ten). An AMC scheme page,
    AMFI/SEBI education URL, or any other Groww path is refused.
    """
    for chunk in chunks:
        url = str(chunk.source_url)
        host = _host(url)
        if not is_citation_allowed(url, settings):
            raise ValueError(f"chunk {chunk.chunk_id} has disallowed source_url: {url}")
        if any(host == amc or host.endswith("." + amc) for amc in AMC_NO_FETCH_HOSTS):
            raise ValueError(f"chunk {chunk.chunk_id} cites an AMC scheme page: {url}")
        if chunk.kind != "scheme":
            raise ValueError(f"chunk {chunk.chunk_id} must be kind=scheme, got {chunk.kind}")
        if not is_groww_scheme_url(url):
            raise ValueError(f"chunk {chunk.chunk_id} is not one of the ten Groww URLs: {url}")
        slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
        if slug != chunk.scheme_id:
            raise ValueError(f"chunk {chunk.chunk_id} cites another scheme's page: {url}")


def build_embedding_function(model_name: str) -> EmbeddingFunction:
    return SentenceTransformerEmbeddingFunction(
        model_name=normalize_embedding_model_name(model_name),
        device="cpu",
        normalize_embeddings=True,
    )


def open_client(
    vectorstore_dir: Path | None = None,
    *,
    ephemeral: bool = False,
) -> chromadb.ClientAPI:
    if ephemeral:
        return chromadb.EphemeralClient()
    assert vectorstore_dir is not None
    vectorstore_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(vectorstore_dir))


def replace_collection(
    client: chromadb.ClientAPI,
    *,
    embedding_function: EmbeddingFunction,
    name: str = COLLECTION_NAME,
) -> Collection:
    existing = {item.name for item in client.list_collections()}
    if name in existing:
        client.delete_collection(name)
    return client.create_collection(
        name=name,
        embedding_function=embedding_function,
        metadata={"hnsw:space": "cosine"},
    )


def add_chunks(collection: Collection, chunks: Sequence[ChunkRecord]) -> int:
    if not chunks:
        return 0
    collection.add(
        ids=[chunk.chunk_id for chunk in chunks],
        documents=[chunk.embed_text for chunk in chunks],
        metadatas=[chunk_to_metadata(chunk) for chunk in chunks],
    )
    return len(chunks)


def build_ingest_manifest(
    chunks: Sequence[ChunkRecord],
    *,
    facts_by_scheme: dict[str, dict[str, Any]] | None = None,
    processed_by_id: dict[str, ParsedDocument] | None = None,
) -> list[dict[str, Any]]:
    facts_by_scheme = facts_by_scheme or {}
    processed_by_id = processed_by_id or {}

    grouped: dict[str, list[ChunkRecord]] = defaultdict(list)
    for chunk in chunks:
        grouped[chunk.document_id].append(chunk)

    rows: list[dict[str, Any]] = []
    for document_id in sorted(grouped):
        doc_chunks = grouped[document_id]
        sample = doc_chunks[0]
        processed = processed_by_id.get(document_id)
        fact_row = facts_by_scheme.get(document_id) or facts_by_scheme.get(sample.scheme_id or "")

        fetched_at = None
        if processed and processed.fetched_at:
            fetched_at = processed.fetched_at
        elif fact_row and fact_row.get("fetched_at"):
            fetched_at = fact_row["fetched_at"]

        last_updated = sample.last_updated.isoformat()
        if fact_row and fact_row.get("last_updated"):
            last_updated = str(fact_row["last_updated"])

        missing_fields: list[str] = []
        if fact_row and isinstance(fact_row.get("missing_fields"), list):
            missing_fields = list(fact_row["missing_fields"])

        rows.append(
            {
                "document_id": document_id,
                "kind": sample.kind,
                "source_url": str(sample.source_url),
                "source_type": sample.source_type,
                "fetched_at": fetched_at,
                "last_updated": last_updated,
                "chunk_count": len(doc_chunks),
                "missing_fields": missing_fields,
            }
        )
    return rows


def write_ingest_manifest(structured_dir: Path, rows: list[dict[str, Any]]) -> Path:
    structured_dir.mkdir(parents=True, exist_ok=True)
    path = structured_dir / INGEST_MANIFEST_NAME
    path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return path


def get_collection(
    *,
    settings: Settings | None = None,
    embedding_function: EmbeddingFunction | None = None,
    create_if_missing: bool = True,
    client: chromadb.ClientAPI | None = None,
) -> Collection:
    active = settings if settings is not None else get_settings()
    active_client = client if client is not None else open_client(active.vectorstore_dir)
    ef = embedding_function or build_embedding_function(active.embedding_model)
    names = {item.name for item in active_client.list_collections()}
    if COLLECTION_NAME in names:
        return active_client.get_collection(name=COLLECTION_NAME, embedding_function=ef)
    if not create_if_missing:
        raise LookupError(f"collection {COLLECTION_NAME!r} not found under {active.vectorstore_dir}")
    return active_client.create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )


def query_chunks(
    query: str,
    *,
    settings: Settings | None = None,
    n_results: int | None = None,
    scheme_id: str | None = None,
    document_id: str | None = None,
    fact_type: str | None = None,
    where: dict[str, Any] | None = None,
    embedding_function: EmbeddingFunction | None = None,
    client: chromadb.ClientAPI | None = None,
) -> list[dict[str, Any]]:
    """Similarity search with optional metadata filters (Phase 3 will use this)."""
    active = settings if settings is not None else get_settings()
    collection = get_collection(
        settings=active,
        embedding_function=embedding_function,
        create_if_missing=False,
        client=client,
    )
    filters: dict[str, Any] = dict(where or {})
    if scheme_id is not None:
        filters["scheme_id"] = scheme_id
    if document_id is not None:
        filters["document_id"] = document_id
    if fact_type is not None:
        filters["fact_type"] = fact_type

    # Chroma requires a single operator when combining keys.
    chroma_where: dict[str, Any] | None = None
    if len(filters) == 1:
        key, value = next(iter(filters.items()))
        chroma_where = {key: value}
    elif len(filters) > 1:
        chroma_where = {"$and": [{key: value} for key, value in filters.items()]}

    top_k = n_results if n_results is not None else active.top_k
    result = collection.query(
        query_texts=[query],
        n_results=top_k,
        where=chroma_where,
        include=["documents", "metadatas", "distances"],
    )
    ids = (result.get("ids") or [[]])[0]
    documents = (result.get("documents") or [[]])[0]
    metadatas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]
    hits: list[dict[str, Any]] = []
    for index, chunk_id in enumerate(ids):
        meta = metadatas[index] or {}
        hits.append(
            {
                "chunk_id": chunk_id,
                "document": documents[index],
                "distance": distances[index],
                "metadata": meta,
                "content": meta.get("content") or documents[index],
                "fact_type": meta.get("fact_type"),
                "scheme_id": meta.get("scheme_id") or None,
                "document_id": meta.get("document_id"),
                "source_url": meta.get("source_url"),
            }
        )
    return hits


def embed_corpus(
    *,
    settings: Settings | None = None,
    chunks: Sequence[ChunkRecord] | None = None,
    embedding_function: EmbeddingFunction | None = None,
    reset_vectorstore: bool = False,
    ephemeral: bool = False,
    client: chromadb.ClientAPI | None = None,
) -> tuple[list[ChunkRecord], list[dict[str, Any]], chromadb.ClientAPI]:
    """Rebuild the Chroma collection from chunks.json and write ingest_manifest.json."""
    active = settings if settings is not None else get_settings()
    loaded = list(chunks) if chunks is not None else load_chunks(active.structured_dir)
    assert_chunks_citation_safe(loaded, active)

    if reset_vectorstore and not ephemeral and client is None and active.vectorstore_dir.exists():
        shutil.rmtree(active.vectorstore_dir)

    ef = embedding_function or build_embedding_function(active.embedding_model)
    active_client = client or open_client(active.vectorstore_dir, ephemeral=ephemeral)
    collection = replace_collection(active_client, embedding_function=ef)
    add_chunks(collection, loaded)

    facts_by_scheme = load_scheme_facts(active.structured_dir)
    try:
        processed = {
            doc.document_id: doc for doc in load_processed_documents(active.processed_dir)
        }
    except Exception:  # noqa: BLE001 - manifest should still write without processed files
        processed = {}

    manifest = build_ingest_manifest(
        loaded,
        facts_by_scheme=facts_by_scheme,
        processed_by_id=processed,
    )
    write_ingest_manifest(active.structured_dir, manifest)
    return loaded, manifest, active_client


def main() -> None:
    chunks, manifest, client = embed_corpus()
    settings = get_settings()
    print(
        f"Indexed {len(chunks)} chunks into {settings.vectorstore_dir} "
        f"(collection={COLLECTION_NAME})"
    )
    print(f"Wrote {settings.structured_dir / INGEST_MANIFEST_NAME} ({len(manifest)} documents)")

    # Exit-criteria smoke checks against the live Groww-only index.
    scheme = "hdfc-mid-cap-fund-direct-growth"
    checks = [
        ("expense ratio", "expense_ratio"),
        ("tax when I redeem", "tax_implication"),
        ("stamp duty on investment", "stamp_duty"),
        ("top holdings portfolio", "holdings"),
        ("registrar transfer agent RTA", "rta"),
    ]
    for query, expected_fact in checks:
        hits = query_chunks(
            query, settings=settings, n_results=3, client=client, scheme_id=scheme
        )
        top = hits[0] if hits else None
        label = top["fact_type"] if top else "none"
        print(f"query={query!r} scheme_id={scheme} top_fact_type={label} expected={expected_fact}")


if __name__ == "__main__":
    main()
