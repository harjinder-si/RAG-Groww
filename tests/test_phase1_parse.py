"""Phase 1 task 1.2: Groww HTML to factual sections. No network; AMFI/SEBI are refused."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.common.config import Settings, get_settings
from src.common.constants import AMFI_EDUCATION_URL, ELSS_URL, SCHEME_FACTSHEET_URLS
from src.common.schemas import PerformancePolicy, SchemeSource, SharedDocument, SourceRegistry
from src.ingestion.fetch import FetchRecord
from src.ingestion.parse import (
    PARSE_MANIFEST_NAME,
    html_to_lines,
    parse_corpus,
    parse_groww_lines,
)

FLEXI = "icici-prudential-flexi-cap-fund-direct-growth"
MID = "hdfc-mid-cap-fund-direct-growth"
GROWW = "https://groww.in/mutual-funds/"


def _p(*items: str) -> str:
    return "".join(f"<p>{item}</p>" for item in items)


def groww_html(
    name: str = "ICICI Prudential Flexi Cap Fund Direct Growth",
    *,
    expense: str = "0.86%",
    exit_load: str = "Exit load of 1%, if redeemed within 1 month.",
    benchmark: str = "BSE 500 Total Return Index",
    rated: str = "Very High",
    lock_in: tuple[str, str] | None = None,
    objective: str = "The scheme seeks long-term capital appreciation.",
    manager: str = "Rajat Chandak",
) -> str:
    holdings = [item for i in range(30) for item in (f"Holding Co {i} Ltd", "Financial", "Equity", "2.00%")]
    parts = [
        f"{name} - NAV, Mutual Fund Performance & Portfolio",
        "Invest in Stocks",
        "Compare Funds",
        "NAV: 03 Dec '26",
        "₹231.18",
        "Min. for SIP",
        "₹100",
        "Fund size (AUM)",
        "₹1,00,687.07 Cr",
        "Expense ratio",
        expense,
        "Rating",
        "4",
        "Return calculator",
        "Historic returns",
        "5 years",
        "₹3,00,000",
        "₹4,52,189",
        "+",
        "50.73",
        "Holdings (",
        *holdings,
        "See All",
        "Minimum investments",
        "Min. for 1st investment",
        "₹500",
        "Min. for 2nd investment",
        "₹500",
        "Min. for SIP",
        "₹100",
        "Understand terms",
        "Expense ratio",
        "A fee payable to a mutual fund house for managing your investments.",
        "Exit Load",
        "01 Jan 2013",
        "Exit load of 5% if redeemed within 9 years.",
        "Exit load, stamp duty and tax",
        "Exit load",
        exit_load,
        "Stamp duty on investment:",
        "0.005% (from July 1st, 2020)",
        "from July 1st 2020",
        "Tax implication",
        "If you redeem within one year, returns are taxed at 20%.",
        "Check past data",
        "Compare similar funds",
        "Name",
        "1Y",
        "Better Fund Direct Growth",
        "+99.99%",
        "Fund management",
        "RC",
        manager,
        "Jun 2021",
        "- Present",
        "View details",
        "Education",
        "Prior to joining he worked at an AMC.",
        "About",
        name,
        f"{name} is a Equity Mutual Fund Scheme launched by ICICI Prudential Mutual Fund.",
        f"{name} is a Equity Mutual Fund Scheme launched by ICICI Prudential Mutual Fund. "
        f"{manager} is the Current Fund Manager of {name}.",
        f"The {name} is rated {rated} risk. Minimum SIP Investment is set to ₹100. "
        "Minimum Lumpsum Investment is ₹500. Exit load of 1%, if redeemed within 1 month.",
        "Investment Objective",
        objective,
        "Fund benchmark",
        benchmark,
        "Scheme Information Document(SID)",
        "Fund house",
        "ICICI Prudential Mutual Fund",
        "Phone",
        "022-12345678",
        "E-mail",
        "care@example.com",
        "Address",
        "One BKC, Mumbai 400051",
        "Registrar & Transfer Agent",
        "Cams",
        "Email",
        "enq_h@camsonline.com",
        "Website",
        "www.camsonline.com",
        "Address",
        "7th Floor, Tower II, Rayala Towers",
    ]
    if lock_in is not None:
        parts[parts.index("Fund benchmark") : parts.index("Fund benchmark")] = [lock_in[0], lock_in[1]]
    parts += [
        "Other plans in the same fund",
        "FAQs",
        "How to Invest in the fund",
        "Log on to your Groww account",
        "Contact Us",
        "Download the App",
        "Top Gainers Stocks",
        "Tata Motors",
        "Past performance is not a guarantee of future returns, footer text outside the page body.",
    ]
    body = _p(*parts)
    return (
        "<!DOCTYPE html><html><head><title>t</title><script>var x = 'Expense ratio 9.99%';</script>"
        f"</head><body><nav>Mutual Funds Stocks</nav>{body}<footer>footer</footer></body></html>"
    )


ELSS_HTML = """<!DOCTYPE html><html><body>
<h1>A Guide to ELSS</h1>
<p>Lock-in Period:</p>
<p>Once invested, the amount is locked in for three years.</p>
</body></html>"""


def _settings(tmp: Path) -> Settings:
    return Settings(
        raw_dir=tmp / "raw",
        processed_dir=tmp / "processed",
        structured_dir=tmp / "structured",
        vectorstore_dir=tmp / "vectorstore",
        chunk_min_tokens=1,
        chunk_max_tokens=180,
        top_k=4,
        strict_structured_only=False,
        llm_model="openai/gpt-oss-120b",
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        citation_allowlist=[
            "groww.in",
            "hdfcfund.com",
            "icicipruamc.com",
            "amfiindia.com",
            "sebi.gov.in",
            "camsonline.com",
        ],
    )


def _registry() -> SourceRegistry:
    schemes = []
    for scheme_id, name, amc in (
        (FLEXI, "ICICI Prudential Flexi Cap Fund Direct Growth", "ICICI Prudential"),
        (MID, "HDFC Mid Cap Fund Direct Growth", "HDFC"),
    ):
        schemes.append(
            SchemeSource(
                scheme_id=scheme_id,
                scheme_name=name,
                amc=amc,
                category="Flexi Cap",
                reference_url=GROWW + scheme_id,
                source_url=GROWW + scheme_id,
                source_type="groww_page",
                allowed=True,
                performance=PerformancePolicy(factsheet_url=SCHEME_FACTSHEET_URLS[scheme_id]),
            )
        )
    return SourceRegistry(
        schemes=schemes,
        shared_documents=[
            SharedDocument(
                document_id="elss-lock-in",
                purpose="elss_lock_in",
                title="SEBI ELSS",
                source_url=ELSS_URL,
                source_type="sebi",
                allowed=True,
            ),
            SharedDocument(
                document_id="amfi-investor-education",
                purpose="refusal_education",
                title="AMFI",
                source_url=AMFI_EDUCATION_URL,
                source_type="amfi",
                allowed=True,
            ),
        ],
    )


def _record(document_id: str, kind: str, url: str, path: str | None = None, gap: str | None = None):
    return FetchRecord(
        document_id=document_id,
        kind=kind,
        source_url=url,
        fetched_at="2026-12-01T10:00:00Z",
        status_code=200 if path else 403,
        path=path,
        renderer="httpx" if path else None,
        gap=gap,
    )


class GrowwParseTests(unittest.TestCase):
    def sections(self, **kwargs) -> dict[str, str]:
        return parse_groww_lines(html_to_lines(groww_html(**kwargs)))

    def test_fees_block_has_label_value_pairs(self) -> None:
        fees = self.sections()["fees"]
        self.assertIn("Expense ratio: 0.86%.", fees)
        self.assertIn("Min. for SIP: ₹100.", fees)
        self.assertIn("Min. for 1st investment: ₹500.", fees)
        self.assertIn("Minimum lumpsum investment: ₹500.", fees)
        self.assertIn("Exit load: Exit load of 1%, if redeemed within 1 month.", fees)
        self.assertIn("Stamp duty on investment: 0.005%", fees)

    def test_stamp_duty_label_and_value_on_one_line_as_in_the_browser_dom(self) -> None:
        html = groww_html().replace(
            "<p>Stamp duty on investment:</p><p>0.005% (from July 1st, 2020)</p>",
            "<p>Stamp duty on investment: 0.005% (from July 1st, 2020)</p>",
        )
        fees = parse_groww_lines(html_to_lines(html))["fees"]
        self.assertIn("Stamp duty on investment: 0.005% (from July 1st, 2020).", fees)

    def test_only_the_current_exit_load_is_kept(self) -> None:
        self.assertNotIn("9 years", self.sections()["fees"])

    def test_risk_and_benchmark(self) -> None:
        sections = self.sections()
        self.assertEqual(sections["risk"], "Riskometer: Very High.")
        self.assertEqual(sections["benchmark"], "Benchmark: BSE 500 Total Return Index.")

    def test_tax_is_its_own_section(self) -> None:
        sections = self.sections()
        self.assertIn("taxed at 20%", sections["tax"])
        self.assertNotIn("how_to", sections)

    def test_objective_managers_aum_nav_holdings_contacts(self) -> None:
        sections = self.sections()
        self.assertIn("long-term capital appreciation", sections["objective"])
        self.assertIn("Rajat Chandak", sections["managers"])
        self.assertIn("NAV: ₹231.18", sections["aum_nav"])
        self.assertIn("Fund size (AUM): ₹1,00,687.07 Cr.", sections["aum_nav"])
        self.assertIn("Holding Co 0 Ltd 2.00%", sections["holdings"])
        self.assertIn("Registrar & Transfer Agent: Cams.", sections["contacts"])
        self.assertIn("care@example.com", sections["contacts"])

    def test_noise_is_never_read(self) -> None:
        sections = self.sections()
        joined = " ".join(sections.values())
        for noise in (
            "Better Fund",
            "99.99",
            "50.73",
            "Historic returns",
            "Compare",
            "Tata Motors",
            "9.99%",
            "Invest in Stocks",
            "Log on to your Groww",
        ):
            self.assertNotIn(noise, joined)

    def test_missing_blocks_are_left_out_not_invented(self) -> None:
        sections = self.sections()
        self.assertNotIn("lock_in", sections)
        html = "<html><body>" + _p("Some Scheme", "Expense ratio", "--", "About") + "</body></html>"
        self.assertEqual(parse_groww_lines(html_to_lines(html)), {})

    def test_lock_in_is_read_when_the_page_publishes_it(self) -> None:
        sections = self.sections(lock_in=("Lock-in", "3 Years"))
        self.assertEqual(sections["lock_in"], "Lock-in: 3 Years.")

    def test_placeholder_benchmark_is_not_stored(self) -> None:
        self.assertNotIn("benchmark", self.sections(benchmark="--"))

    def test_expense_ratio_keeps_the_qualifier_printed_under_it(self) -> None:
        html = groww_html().replace(
            "<p>0.86%</p>",
            "<p>0.59%</p><p>Exclusive of GST & statutory charges</p>",
            1,
        )
        fees = parse_groww_lines(html_to_lines(html))["fees"]
        self.assertIn("Expense ratio: 0.59% (Exclusive of GST & statutory charges).", fees)

    def test_expense_ratio_prefers_hydrated_gst_over_ssr_bare(self) -> None:
        """SSR total TER must not win when the hydrated base TER + GST note is present."""
        lines = html_to_lines(groww_html(expense="0.73%"))
        # Simulate both values in the DOM: early SSR 0.73%, then hydrated 0.59% + GST.
        expense_at = next(i for i, line in enumerate(lines) if line.strip().lower() == "expense ratio")
        lines[expense_at + 1] = "0.73%"
        lines.insert(expense_at + 2, "Expense ratio")
        lines.insert(expense_at + 3, "0.59%")
        lines.insert(expense_at + 4, "Exclusive of GST & statutory charges")
        fees = parse_groww_lines(lines)["fees"]
        self.assertIn("Expense ratio: 0.59% (Exclusive of GST & statutory charges).", fees)
        self.assertNotIn("0.73%", fees)

    def test_expense_ratio_comes_from_the_visible_value(self) -> None:
        self.assertIn("Expense ratio: 1.15%.", self.sections(expense="1.15%")["fees"])


class ParseCorpusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rag-groww-parse-"))
        self.settings = _settings(self.tmp)
        self.settings.raw_dir.mkdir(parents=True)
        self.settings.processed_dir.mkdir(parents=True)
        self.registry = _registry()

    def _write(self, name: str, html: str) -> str:
        (self.settings.raw_dir / name).write_text(html, encoding="utf-8")
        return name

    def _parse(self, records: list[FetchRecord]):
        return parse_corpus(settings=self.settings, registry=self.registry, fetch_records=records)

    def test_groww_page_saved_shared_refused_and_manifest_is_scheme_only(self) -> None:
        records = [
            _record(FLEXI, "scheme", GROWW + FLEXI, self._write(f"{FLEXI}.html", groww_html())),
            _record(MID, "scheme", GROWW + MID, gap="http_403"),
            _record("elss-lock-in", "shared", ELSS_URL, self._write("elss-lock-in.html", ELSS_HTML)),
            _record(
                "amfi-investor-education",
                "shared",
                AMFI_EDUCATION_URL,
                self._write("amfi-investor-education.html", "<html><body><p>AMFI</p></body></html>"),
            ),
        ]
        documents = self._parse(records)
        by_id = {document.document_id: document for document in documents}

        flexi = by_id[FLEXI]
        self.assertIsNone(flexi.gap)
        self.assertEqual(flexi.amc, "ICICI Prudential")
        self.assertEqual(flexi.source_type, "groww_page")
        self.assertEqual(flexi.source_url, GROWW + FLEXI)
        names = {section.name for section in flexi.sections}
        self.assertTrue({"fees", "risk", "benchmark", "tax"}.issubset(names))
        self.assertTrue((self.settings.processed_dir / f"{FLEXI}.json").is_file())

        self.assertEqual(by_id[MID].gap, "fetch_gap:http_403")
        self.assertFalse((self.settings.processed_dir / f"{MID}.json").exists())

        self.assertEqual(by_id["elss-lock-in"].gap, "not_answer_corpus")
        self.assertEqual(by_id["amfi-investor-education"].gap, "not_answer_corpus")
        self.assertFalse((self.settings.processed_dir / "elss-lock-in.json").exists())
        self.assertFalse((self.settings.processed_dir / "amfi-investor-education.json").exists())

        manifest = json.loads(
            (self.settings.processed_dir / PARSE_MANIFEST_NAME).read_text(encoding="utf-8")
        )
        self.assertEqual([row["document_id"] for row in manifest], [FLEXI, MID])
        self.assertEqual(manifest[0]["path"], f"{FLEXI}.json")
        self.assertIsNone(manifest[1]["path"])

    def test_amc_scheme_page_is_never_parsed(self) -> None:
        path = self._write(f"{MID}.html", groww_html("HDFC Mid Cap Fund Direct Growth"))
        record = _record(
            MID, "scheme", "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct", path
        )
        document = self._parse([record])[0]
        self.assertEqual(document.gap, "source_not_a_fetch_target")
        self.assertEqual(document.sections, [])
        self.assertFalse((self.settings.processed_dir / f"{MID}.json").exists())

    def test_groww_url_outside_the_ten_is_never_parsed(self) -> None:
        path = self._write(f"{MID}.html", groww_html("HDFC Mid Cap Fund Direct Growth"))
        record = _record(
            MID, "scheme", "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-growth", path
        )
        self.assertEqual(self._parse([record])[0].gap, "source_not_a_fetch_target")

    def test_wrong_page_for_the_scheme_is_a_gap(self) -> None:
        path = self._write(f"{MID}.html", groww_html("Some Other Fund Direct Growth"))
        document = self._parse([_record(MID, "scheme", GROWW + MID, path)])[0]
        self.assertEqual(document.gap, "scheme_name_not_on_page")

    def test_page_without_facts_is_a_gap(self) -> None:
        path = self._write(
            f"{MID}.html", "<html><body><p>HDFC Mid Cap Fund Direct Growth</p></body></html>"
        )
        document = self._parse([_record(MID, "scheme", GROWW + MID, path)])[0]
        self.assertEqual(document.gap, "no_factual_sections")

    def test_stale_amfi_processed_files_are_deleted(self) -> None:
        stale = self.settings.processed_dir / "amfi-investor-education.json"
        stale.write_text("{}", encoding="utf-8")
        path = self._write(f"{FLEXI}.html", groww_html())
        self._parse([_record(FLEXI, "scheme", GROWW + FLEXI, path)])
        self.assertFalse(stale.exists())
        self.assertTrue((self.settings.processed_dir / PARSE_MANIFEST_NAME).is_file())

    def test_rerun_overwrites_processed_json(self) -> None:
        record = _record(FLEXI, "scheme", GROWW + FLEXI, self._write(f"{FLEXI}.html", groww_html()))
        self._parse([record])
        self._write(f"{FLEXI}.html", groww_html(expense="1.99%"))
        second = self._parse([record])[0]
        fees = next(section.content for section in second.sections if section.name == "fees")
        self.assertIn("1.99%", fees)
        self.assertNotIn("0.86%", fees)
        saved = json.loads((self.settings.processed_dir / f"{FLEXI}.json").read_text(encoding="utf-8"))
        self.assertIn("1.99%", saved["sections"][0]["content"])


class RealSnapshotTests(unittest.TestCase):
    """Runs only when `python -m src.ingestion.fetch` has produced Groww snapshots."""

    def test_ten_groww_pages_yield_core_and_extended_sections(self) -> None:
        settings = get_settings()
        manifest = settings.raw_dir / "fetch_manifest.json"
        if not manifest.is_file():
            self.skipTest("no raw snapshot")
        records = [
            FetchRecord.model_validate(item)
            for item in json.loads(manifest.read_text(encoding="utf-8"))
            if item["kind"] == "scheme"
        ]
        if len(records) != 10 or not all(r.path and (settings.raw_dir / r.path).is_file() for r in records):
            self.skipTest("raw snapshot incomplete")
        from src.ingestion.fetch import load_registry
        from src.ingestion.parse import parse_document

        registry = load_registry(settings)
        for record in records:
            if "groww.in" not in record.source_url:
                self.skipTest("raw snapshot is not the Groww corpus")
            document = parse_document(fetch_record=record, raw_dir=settings.raw_dir, registry=registry)
            self.assertIsNone(document.gap, record.document_id)
            sections = {section.name: section.content for section in document.sections}
            self.assertIn("Expense ratio:", sections["fees"], record.document_id)
            self.assertIn("Exit load:", sections["fees"], record.document_id)
            self.assertIn("Riskometer:", sections["risk"], record.document_id)
            self.assertIn("Benchmark:", sections["benchmark"], record.document_id)
            self.assertIn("Tax implication:", sections["tax"], record.document_id)
            self.assertIn("Investment objective:", sections["objective"], record.document_id)
            self.assertIn("Fund managers:", sections["managers"], record.document_id)
            self.assertIn("Fund size (AUM):", sections["aum_nav"], record.document_id)
            self.assertIn("Holdings:", sections["holdings"], record.document_id)
            self.assertIn("Registrar & Transfer Agent:", sections["contacts"], record.document_id)


if __name__ == "__main__":
    unittest.main()
