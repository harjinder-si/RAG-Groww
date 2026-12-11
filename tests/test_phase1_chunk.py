"""Task 1.5: atomic fact chunks from data/processed. Groww schemes only. No network."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from src.common.config import get_settings, is_groww_scheme_url
from src.common.constants import SCHEME_SOURCE_URLS
from src.ingestion.chunk import (
    CHUNK_MANIFEST_NAME,
    CHUNKS_NAME,
    SCHEME_CHUNK_TYPES,
    approx_tokens,
    chunk_corpus,
    chunk_document,
    load_processed_documents,
)
from src.ingestion.parse import ParsedDocument, ParsedSection

MAX_WORDS = 180

REQUIRED_TYPES = set(SCHEME_CHUNK_TYPES)

FEES = (
    "Expense ratio: 0.59% (Exclusive of GST & statutory charges). Min. for SIP: ₹100. "
    "Min. for 1st investment: ₹100. Min. for 2nd investment: ₹100. "
    "Minimum lumpsum investment: ₹100. Exit load: Exit load of 1% if redeemed within 1 year. "
    "Stamp duty on investment: 0.005% (from July 1st, 2020). Click here to start investing."
)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class SyntheticSchemeTests(unittest.TestCase):
    def _document(self, **overrides: object) -> ParsedDocument:
        base = {
            "document_id": "hdfc-mid-cap-fund-direct-growth",
            "kind": "scheme",
            "scheme_id": "hdfc-mid-cap-fund-direct-growth",
            "scheme_name": "HDFC Mid Cap Fund Direct Growth",
            "amc": "HDFC",
            "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
            "source_type": "groww_page",
            "fetched_at": "2026-12-04T16:50:50Z",
            "sections": [
                ParsedSection(name="fees", content=FEES),
                ParsedSection(name="risk", content="Riskometer: Very High."),
                ParsedSection(
                    name="benchmark",
                    content="Benchmark: NIFTY Midcap 150 Total Return Index.",
                ),
            ],
        }
        base.update(overrides)
        return ParsedDocument.model_validate(base)

    def test_missing_label_skips_that_chunk_and_summary_uses_what_exists(self) -> None:
        chunks = chunk_document(self._document(), settings=get_settings())
        types = {chunk.fact_type for chunk in chunks}
        self.assertIn("expense_ratio", types)
        self.assertIn("min_sip", types)
        self.assertIn("min_lumpsum", types)
        self.assertIn("min_lumpsum_additional", types)
        self.assertIn("exit_load", types)
        self.assertIn("stamp_duty", types)
        self.assertIn("riskometer", types)
        self.assertIn("benchmark", types)
        self.assertIn("scheme_summary", types)
        self.assertNotIn("investment_objective", types)
        self.assertNotIn("Click here", " ".join(chunk.content for chunk in chunks))
        summary = next(chunk for chunk in chunks if chunk.fact_type == "scheme_summary")
        self.assertIn("expense ratio", summary.content)
        self.assertNotIn("Tax implication", summary.content)

    def test_min_lumpsum_prefers_minimum_label_over_first(self) -> None:
        chunks = chunk_document(self._document(), settings=get_settings())
        lump = next(c for c in chunks if c.fact_type == "min_lumpsum")
        self.assertTrue(lump.content.startswith("Minimum lumpsum investment:"))
        self.assertNotIn("Min. for 1st", lump.content)

    def test_oversize_chunk_fails_the_job(self) -> None:
        long_value = " ".join(["word"] * 200)
        document = self._document(
            sections=[ParsedSection(name="tax", content=f"Tax implication: {long_value}.")]
        )
        with self.assertRaises(ValueError):
            chunk_document(document, settings=get_settings())

    def test_gap_and_shared_documents_yield_no_chunks(self) -> None:
        self.assertEqual(chunk_document(self._document(gap="no page"), settings=get_settings()), [])
        shared = self._document(
            kind="shared",
            purpose="refusal_education",
            scheme_id=None,
            scheme_name=None,
            amc=None,
            source_url="https://www.amfiindia.com/investor",
            source_type="amfi",
        )
        self.assertEqual(chunk_document(shared, settings=get_settings()), [])


class ProcessedCorpusTests(unittest.TestCase):
    """Runs against the committed data/processed snapshot."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.settings = get_settings()
        cls.documents = load_processed_documents(cls.settings.processed_dir)
        with tempfile.TemporaryDirectory() as tmp:
            settings = cls.settings.model_copy(update={"structured_dir": Path(tmp)})
            cls.chunks = chunk_corpus(settings=settings, documents=cls.documents)
            cls.manifest = json.loads((Path(tmp) / CHUNK_MANIFEST_NAME).read_text(encoding="utf-8"))
            cls.written = json.loads((Path(tmp) / CHUNKS_NAME).read_text(encoding="utf-8"))

    def test_ten_schemes_only(self) -> None:
        schemes = [doc for doc in self.documents if doc.kind == "scheme"]
        self.assertEqual(len(schemes), 10)
        self.assertEqual(len(self.documents), 10)
        self.assertTrue(all(c.kind == "scheme" for c in self.chunks))

    def test_each_scheme_gets_the_full_fact_type_set(self) -> None:
        for doc in self.documents:
            types = {c.fact_type for c in self.chunks if c.document_id == doc.document_id}
            self.assertEqual(types, REQUIRED_TYPES, doc.document_id)

    def test_total_is_seventeen_per_scheme(self) -> None:
        self.assertEqual(len(SCHEME_CHUNK_TYPES), 17)
        self.assertEqual(len(self.chunks), 170)
        self.assertEqual(len(self.written), 170)
        self.assertEqual(len(self.manifest), 10)

    def test_content_is_verbatim_page_text(self) -> None:
        by_id = {doc.document_id: doc for doc in self.documents}
        for chunk in self.chunks:
            if chunk.fact_type == "scheme_summary":
                continue
            page = _squash(" ".join(s.content for s in by_id[chunk.document_id].sections))
            if chunk.fact_type == "rta":
                for piece in chunk.content.split(". "):
                    piece = piece if piece.endswith(".") else piece + "."
                    # RTA email has no trailing period in some snapshots; accept either.
                    self.assertTrue(
                        piece.rstrip(".") in page or piece in page,
                        chunk.chunk_id,
                    )
            else:
                self.assertIn(chunk.content, page, chunk.chunk_id)

    def test_icici_mid_and_small_have_distinct_additional_lumpsum(self) -> None:
        for scheme_id in (
            "icici-prudential-mid-cap-direct-plan-growth",
            "icici-prudential-small-cap-fund-direct-growth",
        ):
            mine = {c.fact_type: c for c in self.chunks if c.document_id == scheme_id}
            self.assertIn("₹5,000", mine["min_lumpsum"].content)
            self.assertIn("₹1,000", mine["min_lumpsum_additional"].content)
            self.assertNotEqual(mine["min_lumpsum"].content, mine["min_lumpsum_additional"].content)

    def test_equity_vs_silver_fof_tax_never_cross_wired(self) -> None:
        silver_ids = {
            "hdfc-silver-etf-fof-direct-growth",
            "icici-prudential-silver-etf-fof-direct-growth",
        }
        for chunk in self.chunks:
            if chunk.fact_type != "tax_implication":
                continue
            if chunk.document_id in silver_ids:
                self.assertIn("two years", chunk.content)
                self.assertIn("Income Tax slab", chunk.content)
                self.assertNotIn("one year", chunk.content)
            else:
                self.assertIn("one year", chunk.content)
                self.assertIn("12.5%", chunk.content)
                self.assertNotIn("two years", chunk.content)

    def test_summary_numbers_match_the_fact_chunks(self) -> None:
        for doc in self.documents:
            mine = {c.fact_type: c for c in self.chunks if c.document_id == doc.document_id}
            summary = mine["scheme_summary"].content
            er = re.search(r"Expense ratio: (.+)$", mine["expense_ratio"].content)
            assert er is not None
            self.assertIn(er.group(1).rstrip("."), summary)
            sip = re.search(r"Min\. for SIP: (₹[\d,]+)", mine["min_sip"].content)
            assert sip is not None
            self.assertIn(f"minimum SIP {sip.group(1)}", summary)
            lump = re.search(
                r"Minimum lumpsum investment: (₹[\d,]+)", mine["min_lumpsum"].content
            )
            assert lump is not None
            self.assertIn(f"minimum lumpsum {lump.group(1)}", summary)
            exit_rule = re.sub(
                r"(?i)^Exit load:\s*(?:Exit load of\s+)?",
                "",
                mine["exit_load"].content,
            ).rstrip(".")
            self.assertIn(exit_rule, summary)
            risk = re.search(r"Riskometer: (.+?)\.?$", mine["riskometer"].content)
            assert risk is not None
            self.assertIn(risk.group(1).rstrip("."), summary)
            bench = re.search(r"Benchmark: (.+?)\.?$", mine["benchmark"].content)
            assert bench is not None
            self.assertIn(bench.group(1).rstrip("."), summary)
            self.assertIn("objective ", summary)
            self.assertNotIn("Tax implication", summary)
            self.assertLessEqual(approx_tokens(summary), 120)

    def test_embed_text_limits_and_scheme_prefix(self) -> None:
        for chunk in self.chunks:
            self.assertLessEqual(approx_tokens(chunk.embed_text), MAX_WORDS, chunk.chunk_id)
            self.assertTrue(chunk.embed_text.endswith(chunk.content), chunk.chunk_id)
            self.assertTrue(
                chunk.embed_text.startswith(f"{chunk.scheme_name} ("),
                chunk.chunk_id,
            )
            self.assertIn(chunk.scheme_name or "", chunk.embed_text)

    def test_identical_page_text_is_still_distinguishable(self) -> None:
        for fact_type in ("riskometer", "stamp_duty", "min_sip"):
            rows = [c for c in self.chunks if c.fact_type == fact_type]
            self.assertEqual(len(rows), 10, fact_type)
            self.assertEqual(len({c.content for c in rows}), 1, fact_type)
            self.assertEqual(len({c.embed_text for c in rows}), 10, fact_type)

    def test_no_lock_in_or_shared_or_process_chunks(self) -> None:
        types = {c.fact_type for c in self.chunks}
        self.assertNotIn("lock_in", types)
        self.assertFalse(types & {"elss_lock_in", "education", "statements", "capital_gains", "other"})
        for chunk in self.chunks:
            self.assertIsNone(chunk.purpose)
            self.assertNotIn("inflation-beating", chunk.content)
            self.assertNotIn("Benefits of ELSS", chunk.content)
            self.assertNotIn("click here", chunk.content.lower())

    def test_urls_are_the_ten_groww_schemes(self) -> None:
        for chunk in self.chunks:
            url = str(chunk.source_url)
            self.assertIn(url, SCHEME_SOURCE_URLS)
            self.assertTrue(is_groww_scheme_url(url))
            self.assertTrue(url.endswith("/" + (chunk.scheme_id or "")))
            self.assertNotIn("hdfcfund.com", url)
            self.assertNotIn("icicipruamc.com", url)
            self.assertNotIn("amfiindia.com", url)
            self.assertNotIn("sebi.gov.in", url)

    def test_ids_are_unique_and_stable(self) -> None:
        ids = [c.chunk_id for c in self.chunks]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("hdfc-mid-cap-fund-direct-growth__expense_ratio", ids)
        self.assertIn("hdfc-mid-cap-fund-direct-growth__holdings", ids)
        self.assertIn("hdfc-mid-cap-fund-direct-growth__rta", ids)
        self.assertIn("hdfc-mid-cap-fund-direct-growth__scheme_summary", ids)
        self.assertEqual(ids, sorted(ids))
        self.assertFalse(any("amfi" in i or "sebi" in i or "elss" in i for i in ids))

    def test_rta_chunk_includes_registrar(self) -> None:
        for chunk in self.chunks:
            if chunk.fact_type != "rta":
                continue
            self.assertIn("Registrar & Transfer Agent:", chunk.content)
            # RTA email is appended when Groww publishes it under the RTA block.
            if "RTA email:" in chunk.content:
                self.assertIn("@", chunk.content)

    def test_manifest_reports_sizes_and_no_missing_types(self) -> None:
        self.assertEqual(len(self.manifest), 10)
        for row in self.manifest:
            self.assertEqual(row["kind"], "scheme")
            self.assertEqual(row["chunk_count"], 17)
            self.assertLessEqual(row["max_embed_words"], MAX_WORDS)
            self.assertEqual(row["missing_fact_types"], [])
            self.assertEqual(set(row["fact_types"]), REQUIRED_TYPES)


if __name__ == "__main__":
    unittest.main()
