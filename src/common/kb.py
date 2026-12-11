"""Knowledge-base readiness shared by Streamlit UI and the FastAPI backend."""

from __future__ import annotations

import json

from src.common.config import Settings, get_settings
from src.ingestion.embed_index import COLLECTION_NAME, open_client
from src.ingestion.extract_facts import FACTS_NAME

OPERATOR_MESSAGE = (
    "Scheme facts or the vector index is missing or empty. "
    "Rebuild the corpus, then refresh this page."
)


def knowledge_base_status(settings: Settings | None = None) -> str | None:
    """Return an operator message when the KB is missing/empty; else None."""
    active = settings if settings is not None else get_settings()
    facts_path = active.structured_dir / FACTS_NAME
    if not facts_path.is_file():
        return OPERATOR_MESSAGE
    try:
        rows = json.loads(facts_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return OPERATOR_MESSAGE
    if not isinstance(rows, list) or len(rows) == 0:
        return OPERATOR_MESSAGE

    try:
        client = open_client(active.vectorstore_dir)
        names = {item.name for item in client.list_collections()}
        if COLLECTION_NAME not in names:
            return OPERATOR_MESSAGE
        collection = client.get_collection(name=COLLECTION_NAME)
        if collection.count() <= 0:
            return OPERATOR_MESSAGE
    except Exception:
        return OPERATOR_MESSAGE
    return None


def indexed_scheme_count(settings: Settings | None = None) -> int:
    """How many scheme rows are in scheme_facts.json (0 if unreadable)."""
    active = settings if settings is not None else get_settings()
    path = active.structured_dir / FACTS_NAME
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return 0
    return len(rows) if isinstance(rows, list) else 0


def indexed_chunk_count(settings: Settings | None = None) -> int:
    """Chroma collection size (0 if missing or unreadable)."""
    active = settings if settings is not None else get_settings()
    try:
        client = open_client(active.vectorstore_dir)
        names = {item.name for item in client.list_collections()}
        if COLLECTION_NAME not in names:
            return 0
        return int(client.get_collection(name=COLLECTION_NAME).count())
    except Exception:
        return 0
