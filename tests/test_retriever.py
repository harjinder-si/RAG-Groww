"""Task 2.4: hybrid retriever. Uses real chunks.json with a hashing embedder. Offline."""

import unittest
from datetime import date
from unittest.mock import MagicMock

from src.common.constants import SCHEME_SOURCE_URLS
from src.rag.fields import STRUCTURED_FIELDS
from src.rag.retriever import Retriever
from tests.rag_helpers import (
    HDFC_LARGE,
    HDFC_MID,
    ICICI_SILVER,
    build_retriever,
    groww_url,
)

ICICI_MID = "icici-prudential-mid-cap-direct-plan-growth"
ICICI_SMALL = "icici-prudential-small-cap-fund-direct-growth"


class StructuredPathTests(unittest.TestCase):
    def test_resolved_scheme_and_field_return_the_groww_value(self) -> None:
        evidence = build_retriever().retrieve(
            "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", "factual_scheme"
        )
        assert evidence is not None
        self.assertEqual(evidence.mode, "structured")
        self.assertEqual(evidence.field, "expense_ratio")
        self.assertEqual(evidence.value, "0.59% (Exclusive of GST & statutory charges)")
        self.assertEqual(evidence.source_url, groww_url(HDFC_MID))
        self.assertEqual(evidence.chunks, ())
        self.assertTrue(evidence.published)

    def test_sibling_schemes_are_not_mixed_up(self) -> None:
        evidence = build_retriever().retrieve(
            "expense ratio of HDFC Large Cap Fund Direct Growth", "factual_scheme"
        )
        assert evidence is not None
        self.assertEqual(evidence.scheme_id, HDFC_LARGE)
        self.assertEqual(
            evidence.value, "0.81% (Exclusive of GST & statutory charges)"
        )

    def test_tax_and_stamp_come_from_scheme_facts_not_chunks(self) -> None:
        tax = build_retriever().retrieve(
            "How are returns taxed in HDFC Mid Cap Fund Direct Growth?", "factual_scheme"
        )
        assert tax is not None
        self.assertEqual(tax.mode, "structured")
        self.assertEqual(tax.field, "tax_implication")
        self.assertEqual(tax.chunks, ())
        self.assertIn("taxed at 20%", tax.value or "")

        silver = build_retriever().retrieve(
            "Tax on ICICI Prudential Silver ETF FOF Direct Growth", "factual_scheme"
        )
        assert silver is not None
        self.assertEqual(silver.mode, "structured")
        self.assertIn("two years", silver.value or "")
        self.assertIn("Income Tax slab", silver.value or "")

        stamp = build_retriever().retrieve(
            "Stamp duty on ICICI Prudential Silver ETF FOF Direct Growth?", "factual_scheme"
        )
        assert stamp is not None
        self.assertEqual(stamp.mode, "structured")
        self.assertEqual(stamp.field, "stamp_duty")
        self.assertEqual(stamp.chunks, ())
        self.assertEqual(stamp.source_url, groww_url(ICICI_SILVER))

    def test_expanded_structured_fields(self) -> None:
        cases = {
            "What is the AUM of HDFC Mid Cap Fund Direct Growth?": ("aum", "Cr"),
            "What is the NAV of HDFC Mid Cap Fund Direct Growth?": ("nav", None),
            "Who are the fund managers of HDFC Mid Cap Fund Direct Growth?": ("fund_managers", None),
            "What is the investment objective of HDFC Mid Cap Fund Direct Growth?": (
                "investment_objective",
                None,
            ),
            "What is the RTA for HDFC Mid Cap Fund Direct Growth?": ("rta", "Cams"),
            "AMC contact for HDFC Mid Cap Fund Direct Growth?": ("amc_contact", None),
        }
        retriever = build_retriever()
        for question, (field, snippet) in cases.items():
            with self.subTest(question=question):
                evidence = retriever.retrieve(question, "factual_scheme")
                assert evidence is not None
                self.assertEqual(evidence.mode, "structured")
                self.assertEqual(evidence.field, field)
                self.assertEqual(evidence.chunks, ())
                self.assertTrue(evidence.published)
                self.assertTrue(evidence.value)
                if snippet:
                    self.assertIn(snippet, evidence.value or "")

    def test_min_lumpsum_additional_distinct_on_icici_mid_and_small(self) -> None:
        retriever = build_retriever()
        for scheme_id, name in (
            (ICICI_MID, "ICICI Prudential Mid Cap Direct Plan Growth"),
            (ICICI_SMALL, "ICICI Prudential Small Cap Fund Direct Growth"),
        ):
            with self.subTest(scheme=scheme_id):
                additional = retriever.retrieve(
                    f"What is the min for 2nd investment in {name}?", "factual_scheme"
                )
                lumpsum = retriever.retrieve(
                    f"What is the minimum lumpsum investment for {name}?", "factual_scheme"
                )
                assert additional is not None and lumpsum is not None
                self.assertEqual(additional.field, "min_lumpsum_additional")
                self.assertEqual(lumpsum.field, "min_lumpsum")
                self.assertIn("100", additional.value or "")
                self.assertIn("5,000", lumpsum.value or "")
                self.assertNotEqual(additional.value, lumpsum.value)

    def test_lock_in_is_always_not_published_for_schemes(self) -> None:
        evidence = build_retriever().retrieve(
            "What is the lock-in of HDFC Mid Cap Fund Direct Growth?", "factual_scheme"
        )
        assert evidence is not None
        self.assertEqual(evidence.mode, "structured")
        self.assertFalse(evidence.published)
        self.assertIsNone(evidence.value)
        self.assertEqual(evidence.chunks, ())
        self.assertEqual(evidence.source_url, groww_url(HDFC_MID))

    def test_every_scheme_lock_in_is_not_published(self) -> None:
        retriever = build_retriever()
        for scheme in retriever.registry.schemes:
            with self.subTest(scheme=scheme.scheme_id):
                evidence = retriever.retrieve(f"lock-in of {scheme.scheme_name}", "factual_scheme")
                assert evidence is not None
                self.assertFalse(evidence.published)
                self.assertEqual(evidence.source_url, str(scheme.source_url))

    def test_structured_path_does_not_query_chroma(self) -> None:
        retriever = build_retriever()
        original = retriever._collection
        collection = MagicMock()
        retriever._collection = collection
        try:
            evidence = retriever.retrieve(
                "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", "factual_scheme"
            )
            assert evidence is not None
            self.assertEqual(evidence.mode, "structured")
            collection.query.assert_not_called()
            collection.get.assert_not_called()
        finally:
            retriever._collection = original


class ExactChunkPathTests(unittest.TestCase):
    def test_holdings_use_exact_chunk_not_cosine(self) -> None:
        evidence = build_retriever().retrieve(
            "What are the top holdings of HDFC Large Cap Fund Direct Growth?", "factual_scheme"
        )
        assert evidence is not None
        self.assertEqual(evidence.mode, "vector")
        self.assertEqual(evidence.field, "holdings")
        self.assertEqual([c.chunk_id for c in evidence.chunks], [f"{HDFC_LARGE}__holdings"])
        self.assertEqual(evidence.source_url, groww_url(HDFC_LARGE))
        self.assertNotIn("benchmark", (evidence.value or "").lower())

    def test_natural_holdings_phrasing_stays_on_exact_chunk(self) -> None:
        """Synonyms must not fall through to scheme-only cosine (benchmark can win there)."""
        retriever = build_retriever()
        for question in (
            "What stocks does HDFC Large Cap Fund Direct Growth hold?",
            "What does HDFC Large Cap Fund Direct Growth own?",
            "Top 10 companies in HDFC Large Cap Fund Direct Growth",
            "Equity allocation of HDFC Large Cap Fund Direct Growth",
            "Portfolio breakdown of HDFC Large Cap Fund Direct Growth",
        ):
            with self.subTest(question=question):
                evidence = retriever.retrieve(question, "factual_scheme")
                assert evidence is not None
                self.assertEqual(evidence.field, "holdings")
                self.assertEqual([c.chunk_id for c in evidence.chunks], [f"{HDFC_LARGE}__holdings"])
                self.assertNotIn("benchmark", (evidence.value or "").lower())

    def test_holdings_uses_metadata_get_not_query(self) -> None:
        retriever = build_retriever()
        original = retriever._get_collection()
        wrapped = MagicMock()
        wrapped.get.side_effect = original.get
        wrapped.query.side_effect = original.query
        retriever._collection = wrapped
        try:
            evidence = retriever.retrieve(
                "What are the top holdings of HDFC Large Cap Fund Direct Growth?", "factual_scheme"
            )
            assert evidence is not None
            self.assertEqual(evidence.field, "holdings")
            wrapped.get.assert_called()
            wrapped.query.assert_not_called()
        finally:
            retriever._collection = original


class VectorPathTests(unittest.TestCase):
    def test_descriptive_question_filters_on_scheme_and_leads_with_summary(self) -> None:
        evidence = build_retriever().retrieve(
            "Tell me about HDFC Small Cap Fund Direct Growth", "factual_scheme"
        )
        assert evidence is not None
        self.assertEqual(evidence.mode, "vector")
        self.assertEqual(evidence.chunks[0].fact_type, "scheme_summary")
        self.assertTrue(all(c.scheme_id == "hdfc-small-cap-fund-direct-growth" for c in evidence.chunks))
        self.assertTrue(all(c.source_url == evidence.source_url for c in evidence.chunks))
        self.assertIn(evidence.source_url, SCHEME_SOURCE_URLS)
        self.assertLessEqual(len(evidence.chunks), build_retriever().settings.top_k + 1)

    def test_descriptive_never_returns_process_or_education_urls(self) -> None:
        evidence = build_retriever().retrieve(
            "Tell me about HDFC Mid Cap Fund Direct Growth", "factual_scheme"
        )
        assert evidence is not None
        for chunk in evidence.chunks:
            self.assertIn("groww.in/mutual-funds/", chunk.source_url)
            self.assertNotIn("amfiindia", chunk.source_url.lower())
            self.assertNotIn("sebi.gov", chunk.source_url.lower())
            self.assertNotEqual(chunk.fact_type, "education")

    def test_unfiltered_search_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_retriever()._search("minimum SIP", "")


class OutOfCorpusTests(unittest.TestCase):
    def test_unknown_or_ambiguous_schemes_return_none(self) -> None:
        retriever = build_retriever()
        for question in (
            "expense ratio of SBI Bluechip Fund",
            "expense ratio of HDFC Flexi Cap Fund",
            "expense ratio of HDFC Small Cap and ICICI Prudential Small Cap",
            "what is the expense ratio",
        ):
            with self.subTest(question=question):
                self.assertIsNone(retriever.retrieve(question, "factual_scheme"))

    def test_non_factual_intents_retrieve_nothing(self) -> None:
        retriever = build_retriever()
        for intent in ("advisory", "performance", "out_of_scope", "pii_sensitive"):
            with self.subTest(intent=intent):
                self.assertIsNone(retriever.retrieve("expense ratio of HDFC Mid Cap", intent))  # type: ignore[arg-type]

    def test_process_topics_are_not_a_retrieval_path(self) -> None:
        """ELSS / statements are policy refusals — retriever must not invent a process index."""
        retriever = build_retriever()
        for question in (
            "How long is the ELSS lock-in period?",
            "How do I download my capital gains statement?",
            "What does the AMFI disclaimer say?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(retriever.retrieve(question, "factual_scheme"))
                self.assertIsNone(retriever.retrieve(question, "out_of_scope"))


class LoadingTests(unittest.TestCase):
    def test_dates_and_factsheets(self) -> None:
        retriever = build_retriever()
        self.assertIsInstance(retriever.latest_update(), date)
        self.assertEqual(retriever.last_updated(HDFC_MID), retriever.latest_update())
        self.assertEqual(retriever.factsheet_url(HDFC_MID), "https://www.hdfcfund.com/mutual-funds/factsheets")

    def test_facts_url_that_differs_from_the_registry_is_rejected(self) -> None:
        base = build_retriever()
        facts = [
            {
                "scheme_id": HDFC_MID,
                "scheme_name": "HDFC Mid Cap Fund Direct Growth",
                "amc": "HDFC",
                "category": "Mid Cap",
                "source_url": groww_url(HDFC_LARGE),
                "facts": {},
                "last_updated": "2026-12-04",
                "missing_fields": [],
            }
        ]
        with self.assertRaises(ValueError):
            Retriever(base.settings, registry=base.registry, facts=facts, manifest=[])

    def test_structured_field_bucket_matches_plan(self) -> None:
        expected = {
            "expense_ratio",
            "exit_load",
            "stamp_duty",
            "tax_implication",
            "min_sip",
            "min_lumpsum",
            "min_lumpsum_additional",
            "riskometer",
            "benchmark",
            "investment_objective",
            "fund_managers",
            "aum",
            "nav",
            "rta",
            "amc_contact",
            "lock_in",
        }
        self.assertEqual(set(STRUCTURED_FIELDS), expected)


if __name__ == "__main__":
    unittest.main()
