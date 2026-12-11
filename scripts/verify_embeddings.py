"""Basic check: print a few stored embeddings, then ask questions and see if
cosine search (with scheme_id filter) hits the right chunk.

Run from the repo root (uses the same MiniLM model as ingest):

    .venv\\Scripts\\python.exe scripts/verify_embeddings.py
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.config import get_settings
from src.ingestion.embed_index import (
    COLLECTION_NAME,
    build_embedding_function,
    get_collection,
    open_client,
    query_chunks,
)

PREVIEW = 8
TOP_K = 4
SELF_CHECK_MIN_COSINE = 0.98

# Stable ids that exist in the Groww-only index (17 fact types x 10 schemes).
SAMPLE_IDS = (
    "hdfc-mid-cap-fund-direct-growth__expense_ratio",
    "hdfc-large-cap-fund-direct-growth__benchmark",
    "icici-prudential-flexi-cap-fund-direct-growth__exit_load",
    "hdfc-small-cap-fund-direct-growth__holdings",
)


@dataclass(frozen=True)
class Expectation:
    question: str
    scheme_id: str
    fact_type: str
    snippet: str | None = None


# Filtered the way Phase 2 will: resolve scheme first, then search inside it.
QUESTIONS: tuple[Expectation, ...] = (
    Expectation(
        question="What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
        scheme_id="hdfc-mid-cap-fund-direct-growth",
        fact_type="expense_ratio",
        snippet="0.73",
    ),
    Expectation(
        question="What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?",
        scheme_id="icici-prudential-flexi-cap-fund-direct-growth",
        fact_type="exit_load",
        snippet="1%",
    ),
    Expectation(
        question="What is the riskometer classification of HDFC Large Cap Fund Direct Growth?",
        scheme_id="hdfc-large-cap-fund-direct-growth",
        fact_type="riskometer",
        snippet="Very High",
    ),
    Expectation(
        question="What benchmark does HDFC Large Cap Fund Direct Growth track?",
        scheme_id="hdfc-large-cap-fund-direct-growth",
        fact_type="benchmark",
        snippet="NIFTY 100",
    ),
    Expectation(
        question="What is the minimum SIP for HDFC Small Cap Fund Direct Growth?",
        scheme_id="hdfc-small-cap-fund-direct-growth",
        fact_type="min_sip",
        snippet="100",
    ),
    Expectation(
        question="How are returns taxed in HDFC Mid Cap Fund Direct Growth?",
        scheme_id="hdfc-mid-cap-fund-direct-growth",
        fact_type="tax_implication",
        snippet="one year",
    ),
    Expectation(
        question="What is the stamp duty on investment for ICICI Prudential Large Cap Fund Direct Growth?",
        scheme_id="icici-prudential-large-cap-fund-direct-growth",
        fact_type="stamp_duty",
        snippet="0.005%",
    ),
    Expectation(
        question="What are the top holdings of HDFC Large Cap Fund Direct Growth?",
        scheme_id="hdfc-large-cap-fund-direct-growth",
        fact_type="holdings",
        snippet="ICICI Bank",
    ),
    Expectation(
        question="Who are the fund managers of HDFC Mid Cap Fund Direct Growth?",
        scheme_id="hdfc-mid-cap-fund-direct-growth",
        fact_type="fund_managers",
        snippet="Chirag",
    ),
    Expectation(
        question="What is the RTA / registrar for ICICI Prudential Small Cap Fund Direct Growth?",
        scheme_id="icici-prudential-small-cap-fund-direct-growth",
        fact_type="rta",
        snippet="Cams",
    ),
)


def _l2(values: list[float]) -> float:
    return math.sqrt(sum(value * value for value in values))


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _as_floats(vector: object) -> list[float]:
    return [float(value) for value in vector]  # type: ignore[arg-type]


def _preview(vector: list[float]) -> str:
    head = ", ".join(f"{value:+.4f}" for value in vector[:PREVIEW])
    return f"[{head}, ...]"


def _short(text: str, limit: int = 120) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def _matches(hit: dict, expected: Expectation) -> bool:
    return hit.get("fact_type") == expected.fact_type and hit.get("scheme_id") == expected.scheme_id


def _print_stored_embeddings(collection, embedding_fn) -> bool:
    present = set(collection.get(include=[])["ids"])
    sample_ids = [chunk_id for chunk_id in SAMPLE_IDS if chunk_id in present]
    if len(sample_ids) < 3:
        sample_ids = list(collection.get(limit=4, include=[])["ids"])

    stored = collection.get(ids=sample_ids, include=["embeddings", "documents", "metadatas"])
    vectors = [_as_floats(vector) for vector in stored["embeddings"]]
    documents = list(stored["documents"])
    metadatas = list(stored["metadatas"])
    fresh = [_as_floats(vector) for vector in embedding_fn(documents)]

    print(f"\n=== 1. Sample stored embeddings (dim={len(vectors[0])}, first {PREVIEW} dims) ===")
    print("L2 should be ~1.0 (normalized). Re-embed cosine should be ~1.0 (same model).")
    ok = True
    for index, chunk_id in enumerate(stored["ids"]):
        vector = vectors[index]
        norm = _l2(vector)
        cosine = _cosine(vector, fresh[index])
        meta = metadatas[index] or {}
        norm_ok = 0.99 <= norm <= 1.01
        cosine_ok = cosine >= SELF_CHECK_MIN_COSINE
        ok = ok and norm_ok and cosine_ok
        status = "PASS" if norm_ok and cosine_ok else "FAIL"
        print(f"\n  {chunk_id}")
        print(f"    fact_type={meta.get('fact_type')}  scheme_id={meta.get('scheme_id') or '-'}")
        print(f"    vector {_preview(vector)}")
        print(f"    L2={norm:.4f}  re-embed cosine={cosine:.4f}  [{status}]")
        print(f"    text: {_short(documents[index])}")
    return ok


def _print_questions(settings, client, embedding_fn) -> bool:
    questions = [item.question for item in QUESTIONS]
    query_vectors = [_as_floats(vector) for vector in embedding_fn(questions)]

    print(f"\n=== 2. Question → chunk match (scheme_id filtered, top {TOP_K}) ===")
    all_ok = True
    for index, expected in enumerate(QUESTIONS):
        vector = query_vectors[index]
        hits = query_chunks(
            expected.question,
            settings=settings,
            n_results=TOP_K,
            client=client,
            embedding_function=embedding_fn,
            scheme_id=expected.scheme_id,
        )
        rank = next((i + 1 for i, hit in enumerate(hits) if _matches(hit, expected)), None)
        passed = rank is not None
        if passed and expected.snippet:
            matched = hits[rank - 1]
            blob = f"{matched.get('content') or ''} {matched.get('document') or ''}"
            if expected.snippet.lower() not in blob.lower():
                passed = False

        all_ok = all_ok and passed
        print(f"\nQ: {expected.question}")
        print(f"   query vector {_preview(vector)}  L2={_l2(vector):.4f}")
        print(f"   expected: {expected.scheme_id} / {expected.fact_type}")
        if not hits:
            print("   no hits")
        for place, hit in enumerate(hits, start=1):
            similarity = 1.0 - float(hit["distance"])
            mark = "  <-- match" if _matches(hit, expected) else ""
            print(
                f"   {place}. sim={similarity:.3f}  "
                f"{hit.get('scheme_id')}  fact={hit.get('fact_type')}{mark}"
            )
            print(f"      {_short(str(hit.get('content') or ''))}")
        print(f"   [{'PASS' if passed else 'FAIL'}] rank={rank}")
    return all_ok


def _print_unfiltered_demo(settings, client, embedding_fn) -> None:
    """Show why Phase 2 must filter by scheme_id (clone facts confuse unfiltered search)."""
    question = "What is the minimum SIP amount?"
    print("\n=== 3. Demo: same question WITHOUT scheme filter (expect sibling noise) ===")
    print(f"Q: {question}")
    hits = query_chunks(
        question,
        settings=settings,
        n_results=5,
        client=client,
        embedding_function=embedding_fn,
    )
    for place, hit in enumerate(hits, start=1):
        similarity = 1.0 - float(hit["distance"])
        print(
            f"   {place}. sim={similarity:.3f}  {hit.get('scheme_id')}  fact={hit.get('fact_type')}"
        )
        print(f"      {_short(str(hit.get('content') or ''))}")
    print("   (All min_sip contents are identical ₹100 — filter by scheme_id in Phase 2.)")


def main() -> int:
    settings = get_settings()
    print(f"Loading embedding model: {settings.embedding_model}", flush=True)
    embedding_fn = build_embedding_function(settings.embedding_model)
    print("Model ready. Opening Chroma collection...", flush=True)
    try:
        client = open_client(settings.vectorstore_dir)
        collection = get_collection(
            settings=settings,
            embedding_function=embedding_fn,
            create_if_missing=False,
            client=client,
        )
    except LookupError as exc:
        print(exc)
        print("Build the index first: python -m src.ingestion.embed_index")
        return 1

    count = collection.count()
    print(f"Collection: {COLLECTION_NAME}  chunks={count}  path={settings.vectorstore_dir}", flush=True)
    if count == 0:
        print("Collection is empty.")
        return 1

    stored_ok = _print_stored_embeddings(collection, embedding_fn)
    questions_ok = _print_questions(settings, client, embedding_fn)
    _print_unfiltered_demo(settings, client, embedding_fn)

    print("\n=== Summary ===")
    print(f"  stored vectors match this model: {'PASS' if stored_ok else 'FAIL'}")
    print(f"  filtered questions hit right chunk: {'PASS' if questions_ok else 'FAIL'}")
    if stored_ok and questions_ok:
        print("Embeddings look correct for the Groww-only index.")
        return 0
    print("Embedding check failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
