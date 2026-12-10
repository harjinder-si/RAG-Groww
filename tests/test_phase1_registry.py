"""Phase 0/1 exit criteria for the official source registry. No network calls."""

import json
import unittest
from urllib.parse import urlparse

from src.common.config import get_settings, is_citation_allowed, is_fetch_target
from src.common.constants import AMFI_EDUCATION_URL, ELSS_URL, SCHEME_SOURCE_URLS, SEBI_EDUCATION_URL
from src.common.schemas import SourceRegistry
from src.ingestion.schemes import build_source_registry

EXPECTED_IDS = {
    "hdfc-mid-cap-fund-direct-growth",
    "hdfc-small-cap-fund-direct-growth",
    "hdfc-large-cap-fund-direct-growth",
    "hdfc-silver-etf-fof-direct-growth",
    "hdfc-multi-cap-fund-direct-growth",
    "icici-prudential-small-cap-fund-direct-growth",
    "icici-prudential-large-cap-fund-direct-growth",
    "icici-prudential-silver-etf-fof-direct-growth",
    "icici-prudential-mid-cap-direct-plan-growth",
    "icici-prudential-flexi-cap-fund-direct-growth",
}


class SourceRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        get_settings.cache_clear()
        self.registry = build_source_registry()
        path = get_settings().structured_dir / "source_registry.json"
        self.saved = SourceRegistry.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def test_file_matches_the_builder(self) -> None:
        self.assertEqual(self.registry.model_dump(mode="json"), self.saved.model_dump(mode="json"))

    def test_exactly_the_ten_schemes_and_both_amcs(self) -> None:
        ids = [scheme.scheme_id for scheme in self.registry.schemes]
        self.assertEqual(len(ids), 10)
        self.assertEqual(set(ids), EXPECTED_IDS)
        amcs = {scheme.amc for scheme in self.registry.schemes}
        self.assertEqual(amcs, {"HDFC", "ICICI Prudential"})
        self.assertEqual(sum(scheme.amc == "HDFC" for scheme in self.registry.schemes), 5)
        self.assertEqual(sum(scheme.amc == "ICICI Prudential" for scheme in self.registry.schemes), 5)

    def test_every_scheme_is_scraped_and_cited_from_its_groww_url(self) -> None:
        for scheme in self.registry.schemes:
            self.assertIsNotNone(scheme.source_url, scheme.scheme_id)
            self.assertIsNone(scheme.gap, scheme.scheme_id)
            self.assertTrue(scheme.allowed, scheme.scheme_id)
            self.assertEqual(scheme.source_type, "groww_page")
            source_url = str(scheme.source_url).rstrip("/")
            self.assertEqual(source_url, str(scheme.reference_url).rstrip("/"))
            self.assertIn(source_url, SCHEME_SOURCE_URLS)
            self.assertEqual(urlparse(source_url).hostname, "groww.in")
            self.assertTrue(is_citation_allowed(source_url), source_url)
            self.assertTrue(is_fetch_target(source_url), source_url)
            self.assertIsNotNone(scheme.performance)
            self.assertFalse(scheme.performance.quotes_numbers)
            factsheet = str(scheme.performance.factsheet_url)
            self.assertTrue(is_citation_allowed(factsheet), factsheet)
            self.assertFalse(is_fetch_target(factsheet), factsheet)
            host = urlparse(factsheet).hostname or ""
            self.assertTrue(host.endswith("hdfcfund.com") or host.endswith("icicipruamc.com"))

    def test_shared_documents_are_empty_and_refusal_urls_are_not_fetch_targets(self) -> None:
        self.assertEqual(self.registry.shared_documents, [])
        self.assertEqual(self.saved.shared_documents, [])
        for url in (ELSS_URL, AMFI_EDUCATION_URL, SEBI_EDUCATION_URL):
            self.assertTrue(is_citation_allowed(url), url)
            self.assertFalse(is_fetch_target(url), url)


if __name__ == "__main__":
    unittest.main()
