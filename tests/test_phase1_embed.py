"""Task 1.6: embed Groww scheme chunks into Chroma and write the ingest manifest.

No network, no model download. Shared / AMFI / SEBI answer chunks are out of scope.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from src.common.config import get_settings
from src.common.schemas import ChunkRecord
from src.ingestion.chunk import SCHEME_CHUNK_TYPES, chunk_corpus, load_processed_documents
from src.ingestion.embed_index import (
    COLLECTION_NAME,
    INGEST_MANIFEST_NAME,
    assert_chunks_citation_safe,
    build_ingest_manifest,
    chunk_to_metadata,
    embed_corpus,
    get_collection,
    normalize_embedding_model_name,
    query_chunks,
)
from src.ingestion.extract_facts import extract_corpus
from src.ingestion.schemes import build_source_registry

HDFC_MID = "hdfc-mid-cap-fund-direct-growth"
GROWW_HDFC_MID = f"https://groww.in/mutual-funds/{HDFC_MID}"
EXPECTED_CHUNKS = 10 * len(SCHEME_CHUNK_TYPES)  # 17 × 10 = 170


class FakeEmbeddingFunction(EmbeddingFunction):
    """Deterministic bag-of-words hashing vectors, so tests need no model download."""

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


def _chunk(**overrides: object) -> ChunkRecord:
    base = {
        "chunk_id": f"{HDFC_MID}__expense_ratio",
        "document_id": HDFC_MID,
        "scheme_id": HDFC_MID,
        "scheme_name": "HDFC Mid Cap Fund Direct Growth",
        "amc": "HDFC",
        "section": "fees",
        "fact_type": "expense_ratio",
        "source_url": GROWW_HDFC_MID,
        "source_type": "groww_page",
        "kind": "scheme",
        "last_updated": "2026-12-04",
        "content": "Expense ratio: 0.59%.",
        "embed_text": "HDFC Mid Cap Fund Direct Growth (HDFC) | expense ratio / TER: Expense ratio: 0.59%.",
    }
    base.update(overrides)
    return ChunkRecord.model_validate(base)


class CitationSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = get_settings()

    def test_groww_scheme_chunk_passes(self) -> None:
        assert_chunks_citation_safe([_chunk()], self.settings)

    def test_amc_scheme_page_fails_the_job(self) -> None:
        sneaky = ChunkRecord.model_construct(
            **{
                **_chunk().model_dump(mode="python"),
                "source_url": "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct",
            }
        )
        with self.assertRaises(ValueError):
            assert_chunks_citation_safe([sneaky], self.settings)

    def test_groww_url_outside_the_ten_fails(self) -> None:
        with self.assertRaises(Exception):
            _chunk(source_url="https://groww.in/mutual-funds/some-other-fund")

    def test_scheme_chunk_citing_another_scheme_fails(self) -> None:
        other = "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth"
        with self.assertRaises(ValueError):
            assert_chunks_citation_safe([_chunk(source_url=other)], self.settings)

    def test_scheme_chunk_may_not_cite_amfi(self) -> None:
        bad = ChunkRecord.model_construct(
            **{**_chunk().model_dump(mode="python"), "source_url": "https://www.amfiindia.com/investor"}
        )
        with self.assertRaises(ValueError):
            assert_chunks_citation_safe([bad], self.settings)


class HelperTests(unittest.TestCase):
    def test_normalize_model_name(self) -> None:
        self.assertEqual(
            normalize_embedding_model_name("sentence-transformers/all-MiniLM-L6-v2"),
            "all-MiniLM-L6-v2",
        )

    def test_metadata_has_no_nulls(self) -> None:
        meta = chunk_to_metadata(_chunk())
        self.assertTrue(all(value is not None for value in meta.values()))
        self.assertEqual(meta["scheme_id"], HDFC_MID)
        self.assertEqual(meta["fact_type"], "expense_ratio")
        self.assertEqual(meta["kind"], "scheme")

    def test_ingest_manifest_includes_missing_fields(self) -> None:
        facts = {
            HDFC_MID: {
                "scheme_id": HDFC_MID,
                "missing_fields": ["lock_in"],
                "fetched_at": "2026-12-04T16:50:50Z",
                "last_updated": "2026-12-04",
            }
        }
        rows = build_ingest_manifest([_chunk()], facts_by_scheme=facts)
        by_id = {row["document_id"]: row for row in rows}
        self.assertEqual(by_id[HDFC_MID]["missing_fields"], ["lock_in"])
        self.assertEqual(by_id[HDFC_MID]["kind"], "scheme")


class EmbedCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        base = get_settings()
        root = Path(cls.tmp.name)
        cls.settings = base.model_copy(
            update={
                "structured_dir": root / "structured",
                "vectorstore_dir": root / "vectorstore",
            }
        )
        documents = load_processed_documents(base.processed_dir)
        registry = build_source_registry()
        extract_corpus(settings=cls.settings, registry=registry, documents=documents)
        cls.chunks = chunk_corpus(settings=cls.settings, documents=documents)
        cls.fake = FakeEmbeddingFunction()
        _, cls.manifest, cls.client = embed_corpus(
            settings=cls.settings, embedding_function=cls.fake, ephemeral=True
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_collection_holds_every_chunk_once(self) -> None:
        collection = get_collection(
            settings=self.settings, embedding_function=self.fake, client=self.client
        )
        self.assertEqual(collection.name, COLLECTION_NAME)
        self.assertEqual(collection.count(), EXPECTED_CHUNKS)
        self.assertEqual(len(self.chunks), EXPECTED_CHUNKS)

    def test_rebuild_replaces_without_duplicates(self) -> None:
        _, _, client = embed_corpus(
            settings=self.settings, embedding_function=self.fake, client=self.client
        )
        collection = get_collection(settings=self.settings, embedding_function=self.fake, client=client)
        self.assertEqual(collection.count(), EXPECTED_CHUNKS)
        ids = collection.get()["ids"]
        self.assertEqual(len(ids), len(set(ids)))

    def test_manifest_written_with_ten_scheme_rows_only(self) -> None:
        saved = json.loads(
            (self.settings.structured_dir / INGEST_MANIFEST_NAME).read_text(encoding="utf-8")
        )
        self.assertEqual(len(saved), 10)
        self.assertTrue(all(row["kind"] == "scheme" for row in saved))
        mid = next(row for row in saved if row["document_id"] == HDFC_MID)
        self.assertEqual(mid["chunk_count"], len(SCHEME_CHUNK_TYPES))
        self.assertEqual(mid["missing_fields"], ["lock_in"])
        for row in saved:
            self.assertTrue(row["source_url"].startswith("https://groww.in/mutual-funds/"))
            self.assertNotIn("hdfcfund.com", row["source_url"])
            self.assertNotIn("icicipruamc.com", row["source_url"])
            self.assertNotIn("amfiindia.com", row["source_url"])
            self.assertNotIn("sebi.gov.in", row["source_url"])

    def test_scheme_filter_returns_only_that_scheme_with_its_groww_url(self) -> None:
        hits = query_chunks(
            "expense ratio TER",
            settings=self.settings,
            scheme_id=HDFC_MID,
            n_results=3,
            embedding_function=self.fake,
            client=self.client,
        )
        self.assertEqual(hits[0]["fact_type"], "expense_ratio")
        for hit in hits:
            self.assertEqual(hit["scheme_id"], HDFC_MID)
            self.assertEqual(hit["source_url"], GROWW_HDFC_MID)

    def test_sample_queries_return_expected_fact_types(self) -> None:
        cases = [
            ("expense ratio TER", "expense_ratio"),
            ("tax on redemption if I redeem", "tax_implication"),
            ("stamp duty on investment", "stamp_duty"),
            ("top holdings portfolio", "holdings"),
            ("registrar transfer agent RTA email", "rta"),
        ]
        for query, expected in cases:
            hits = query_chunks(
                query,
                settings=self.settings,
                scheme_id=HDFC_MID,
                n_results=1,
                embedding_function=self.fake,
                client=self.client,
            )
            self.assertTrue(hits, query)
            self.assertEqual(hits[0]["fact_type"], expected, query)

    def test_index_has_no_shared_or_process_chunks(self) -> None:
        collection = get_collection(
            settings=self.settings, embedding_function=self.fake, client=self.client
        )
        payload = collection.get(include=["metadatas"])
        kinds = {meta.get("kind") for meta in payload["metadatas"]}
        purposes = {meta.get("purpose") for meta in payload["metadatas"]}
        fact_types = {meta.get("fact_type") for meta in payload["metadatas"]}
        self.assertEqual(kinds, {"scheme"})
        self.assertEqual(purposes, {""})
        self.assertNotIn("elss_lock_in", fact_types)
        self.assertNotIn("education", fact_types)

    def test_job_fails_before_embedding_on_a_bad_citation(self) -> None:
        bad = ChunkRecord.model_construct(
            **{
                **_chunk().model_dump(mode="python"),
                "source_url": "https://www.icicipruamc.com/mutual-fund/equity-funds/x/1",
            }
        )
        with self.assertRaises(ValueError):
            embed_corpus(
                settings=self.settings,
                chunks=[bad],
                embedding_function=self.fake,
                ephemeral=True,
            )


if __name__ == "__main__":
    unittest.main()
