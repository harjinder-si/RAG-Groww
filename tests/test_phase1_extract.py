"""Task 1.4: extract scheme facts from the parsed Groww pages. No network."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.common.config import get_settings, is_groww_scheme_url
from src.common.constants import SCHEME_SOURCE_URLS
from src.ingestion import labels
from src.ingestion.chunk import load_processed_documents
from src.ingestion.extract_facts import (
    FACT_FIELDS,
    FACTS_NAME,
    build_scheme_rows,
    extract_corpus,
    extract_expense_ratio,
    extract_scheme_facts,
    labeled_values,
)
from src.ingestion.parse import ParsedDocument, ParsedSection
from src.ingestion.schemes import build_source_registry

FEES = (
    "Expense ratio: 0.59% (Exclusive of GST & statutory charges). Min. for SIP: ₹100. "
    "Min. for 1st investment: ₹5,000. Min. for 2nd investment: ₹1,000. "
    "Minimum lumpsum investment: ₹5,000. Exit load: Exit load of 1% if redeemed within 1 year. "
    "Stamp duty on investment: 0.005% (from July 1st, 2020)."
)

PUBLISHED = (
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
)


def _document(**overrides: object) -> ParsedDocument:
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
            ParsedSection(name="benchmark", content="Benchmark: NIFTY Midcap 150 Total Return Index."),
            ParsedSection(
                name="tax",
                content=(
                    "Tax implication: If you redeem within one year, returns are taxed at 20%. "
                    "If you redeem after one year, returns exceeding Rs 1.25 lakh in a financial year "
                    "are taxed at 12.5%."
                ),
            ),
            ParsedSection(
                name="objective",
                content="Investment objective: The scheme seeks mid-cap appreciation.",
            ),
            ParsedSection(name="managers", content="Fund managers: Chirag Setalvad, Dhruv Muchhal."),
            ParsedSection(
                name="aum_nav",
                content="NAV: ₹231.18 (as of 03 Dec '26). Fund size (AUM): ₹1,00,687.07 Cr.",
            ),
            ParsedSection(name="holdings", content="Holdings: Repo 7.02%; Federal Bank 4.31%."),
            ParsedSection(
                name="contacts",
                content=(
                    "Registrar & Transfer Agent: Cams. RTA email: enq_h@camsonline.com. "
                    "AMC contact: Phone 022 – 66316333."
                ),
            ),
        ],
    }
    base.update(overrides)
    return ParsedDocument.model_validate(base)


class LabelTests(unittest.TestCase):
    def test_split_keeps_decimal_points_inside_values(self) -> None:
        found = labels.split_labeled(
            "Tax implication: returns exceeding Rs 1.25 lakh are taxed at 12.5%."
        )
        self.assertEqual(found[labels.TAX_IMPLICATION], "returns exceeding Rs 1.25 lakh are taxed at 12.5%.")

    def test_split_finds_every_fee_label(self) -> None:
        found = labels.split_labeled(FEES)
        for label in (
            labels.EXPENSE_RATIO,
            labels.MIN_SIP,
            labels.MIN_FIRST,
            labels.MIN_SECOND,
            labels.MIN_LUMPSUM,
            labels.EXIT_LOAD,
            labels.STAMP_DUTY,
        ):
            self.assertIn(label, found)
        self.assertEqual(found[labels.MIN_SIP], "₹100.")


class ExtractFactsTests(unittest.TestCase):
    def test_expense_ratio_prefers_gst_qualified_over_bare_ssr(self) -> None:
        """If fees text still has a GST form, never keep a bare labeled SSR TER."""
        document = _document(
            sections=[
                ParsedSection(
                    name="fees",
                    content=(
                        "Expense ratio: 0.73%. "
                        "Expense ratio: 0.59% (Exclusive of GST & statutory charges). "
                        "Min. for SIP: ₹100."
                    ),
                ),
            ]
        )
        # labeled_values keeps the first Label: value; extract must still prefer GST.
        values = labeled_values(document)
        self.assertEqual(values[labels.EXPENSE_RATIO], "0.73%.")
        self.assertEqual(
            extract_expense_ratio(values, document),
            "0.59% (Exclusive of GST & statutory charges)",
        )

    def test_maps_labels_onto_scheme_facts(self) -> None:
        facts, missing = extract_scheme_facts(_document())
        self.assertEqual(facts.expense_ratio, "0.59% (Exclusive of GST & statutory charges)")
        self.assertEqual(facts.exit_load, "1% if redeemed within 1 year")
        self.assertEqual(facts.stamp_duty, "0.005% (from July 1st, 2020)")
        self.assertIn("taxed at 12.5%", facts.tax_implication or "")
        self.assertEqual(facts.min_sip, "₹100")
        self.assertEqual(facts.min_lumpsum, "₹5,000")
        self.assertEqual(facts.min_lumpsum_additional, "₹1,000")
        self.assertEqual(facts.riskometer, "Very High")
        self.assertEqual(facts.benchmark, "NIFTY Midcap 150 Total Return Index")
        self.assertEqual(facts.investment_objective, "The scheme seeks mid-cap appreciation")
        self.assertEqual(facts.fund_managers, "Chirag Setalvad, Dhruv Muchhal")
        self.assertEqual(facts.nav, "₹231.18 (as of 03 Dec '26)")
        self.assertEqual(facts.aum, "₹1,00,687.07 Cr")
        self.assertEqual(facts.rta, "Cams; enq_h@camsonline.com")
        self.assertEqual(facts.amc_contact, "Phone 022 – 66316333")
        self.assertIsNone(facts.lock_in)
        self.assertEqual(missing, ["lock_in"])

    def test_unpublished_field_is_null_not_guessed(self) -> None:
        fees_without_exit = FEES.split(" Exit load:")[0]
        document = _document(
            sections=[
                ParsedSection(name="fees", content=fees_without_exit),
                ParsedSection(name="risk", content="Riskometer: Very High."),
            ]
        )
        facts, missing = extract_scheme_facts(document)
        self.assertIsNone(facts.exit_load)
        self.assertIsNone(facts.benchmark)
        self.assertIsNone(facts.nav)
        self.assertIn("exit_load", missing)
        self.assertIn("benchmark", missing)
        self.assertIn("nav", missing)

    def test_unknown_risk_level_is_null(self) -> None:
        document = _document(sections=[ParsedSection(name="risk", content="Riskometer: Mystery.")])
        facts, _ = extract_scheme_facts(document)
        self.assertIsNone(facts.riskometer)

    def test_lumpsum_falls_back_to_first_investment(self) -> None:
        fees = "Min. for 1st investment: ₹500. Min. for SIP: ₹100."
        facts, _ = extract_scheme_facts(_document(sections=[ParsedSection(name="fees", content=fees)]))
        self.assertEqual(facts.min_lumpsum, "₹500")

    def test_last_updated_is_the_snapshot_date(self) -> None:
        registry = build_source_registry()
        rows = build_scheme_rows([_document()], registry)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["last_updated"], "2026-12-04")
        self.assertEqual(rows[0]["source_url"], "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth")

    def test_rows_with_a_gap_are_skipped(self) -> None:
        registry = build_source_registry()
        rows = build_scheme_rows([_document(gap="no content")], registry)
        self.assertEqual(rows, [])


class ProcessedCorpusTests(unittest.TestCase):
    """Runs against the committed data/processed snapshot."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.settings = get_settings()
        cls.registry = build_source_registry()
        cls.documents = load_processed_documents(cls.settings.processed_dir)

    def test_ten_rows_each_on_its_registry_groww_url(self) -> None:
        rows = build_scheme_rows(self.documents, self.registry)
        self.assertEqual(len(rows), 10)
        registry_urls = {scheme.scheme_id: str(scheme.source_url) for scheme in self.registry.schemes}
        for row in rows:
            self.assertEqual(row["source_url"], registry_urls[row["scheme_id"]])
            self.assertIn(row["source_url"], SCHEME_SOURCE_URLS)
            self.assertTrue(is_groww_scheme_url(str(row["source_url"])))
            self.assertEqual(set(row["facts"]), set(FACT_FIELDS))

    def test_published_fields_are_filled_for_every_scheme(self) -> None:
        for row in build_scheme_rows(self.documents, self.registry):
            facts = row["facts"]
            for field in PUBLISHED:
                self.assertTrue(facts[field], f"{row['scheme_id']}: {field} missing")
            self.assertEqual(row["missing_fields"], ["lock_in"])

    def test_expense_ratios_keep_gst_qualifier_not_bare_ssr_ter(self) -> None:
        """Hydrated Groww pages publish Exclusive of GST; bare total TER must not be stored."""
        rows = build_scheme_rows(self.documents, self.registry)
        self.assertEqual(len(rows), 10)
        for row in rows:
            expense = row["facts"]["expense_ratio"]
            with self.subTest(scheme=row["scheme_id"], expense=expense):
                self.assertRegex(expense, r"\d+(\.\d+)?%")
                self.assertIn(
                    "Exclusive of GST",
                    expense,
                    f"{row['scheme_id']} expense_ratio looks like SSR total TER: {expense!r}",
                )
                # Mid Cap regression lock: visitor base TER, not 0.73% SSR.
                if row["scheme_id"] == "hdfc-mid-cap-fund-direct-growth":
                    self.assertIn("0.59%", expense)
                    self.assertNotIn("0.73%", expense)

    def test_icici_mid_and_small_keep_distinct_additional_lumpsum(self) -> None:
        rows = {row["scheme_id"]: row for row in build_scheme_rows(self.documents, self.registry)}
        for scheme_id in (
            "icici-prudential-mid-cap-direct-plan-growth",
            "icici-prudential-small-cap-fund-direct-growth",
        ):
            facts = rows[scheme_id]["facts"]
            self.assertEqual(facts["min_lumpsum"], "₹5,000")
            self.assertEqual(facts["min_lumpsum_additional"], "₹100")

    def test_silver_and_equity_tax_rules_are_not_cross_wired(self) -> None:
        rows = {row["scheme_id"]: row for row in build_scheme_rows(self.documents, self.registry)}
        equity = rows["hdfc-mid-cap-fund-direct-growth"]["facts"]["tax_implication"]
        silver = rows["hdfc-silver-etf-fof-direct-growth"]["facts"]["tax_implication"]
        self.assertIn("one year", equity.lower())
        self.assertIn("12.5%", equity)
        self.assertIn("two years", silver.lower())
        self.assertIn("slab", silver.lower())

    def test_source_url_is_never_an_amc_host(self) -> None:
        """AMC emails may appear inside Groww `amc_contact` text; citation URL must stay Groww."""
        for row in build_scheme_rows(self.documents, self.registry):
            url = str(row["source_url"]).lower()
            self.assertTrue(url.startswith("https://groww.in/mutual-funds/"))
            self.assertNotIn("hdfcfund.com", url)
            self.assertNotIn("icicipruamc.com", url)

    def test_extract_corpus_writes_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = self.settings.model_copy(update={"structured_dir": Path(tmp)})
            rows = extract_corpus(settings=settings, registry=self.registry, documents=self.documents)
            saved = json.loads((Path(tmp) / FACTS_NAME).read_text(encoding="utf-8"))
        self.assertEqual(len(saved), len(rows))
        self.assertEqual(len(saved), 10)


if __name__ == "__main__":
    unittest.main()
