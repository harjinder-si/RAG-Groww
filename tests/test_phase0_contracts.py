"""Phase 0 exit criteria: allowlist and required scheme fields. No network calls."""

import unittest
from datetime import date

from pydantic import ValidationError

from src.common.config import (
    Settings,
    get_settings,
    is_citation_allowed,
    is_fetch_target,
    is_refusal_link,
    load_settings,
)
from src.common.constants import (
    AMFI_EDUCATION_URL,
    CAMS_URL,
    DISCLAIMER,
    ELSS_URL,
    FACTSHEET_URLS,
    HDFC_FACTSHEET_URL,
    REFUSAL_EDUCATION_URLS,
    SCHEME_SOURCE_URLS,
    SEBI_EDUCATION_URL,
    last_updated_footer,
)
from src.common.schemas import Answer, SchemeFacts, SchemeRecord
from src.rag.models import CLASSIFIER_LABELS


class AllowlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        get_settings.cache_clear()

    def test_ten_groww_scheme_urls_are_allowed_and_other_groww_paths_are_not(self) -> None:
        self.assertEqual(len(SCHEME_SOURCE_URLS), 10)
        for url in SCHEME_SOURCE_URLS:
            self.assertTrue(is_citation_allowed(url), url)
            self.assertTrue(is_fetch_target(url), url)
        self.assertTrue(
            is_citation_allowed("https://www.groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth")
        )
        rejected = [
            "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-growth",
            "https://groww.in/blog/best-mutual-funds",
            "https://exampleblog.com/best-mutual-funds",
            "https://www.moneycontrol.com/mutual-funds/",
            "https://www.valueresearchonline.com/funds/",
        ]
        for url in rejected:
            self.assertFalse(is_citation_allowed(url), url)
            self.assertFalse(is_fetch_target(url), url)

    def test_refusal_links_are_citable_but_not_fetch_targets(self) -> None:
        for url in (AMFI_EDUCATION_URL, SEBI_EDUCATION_URL, ELSS_URL, CAMS_URL, *REFUSAL_EDUCATION_URLS):
            self.assertTrue(is_citation_allowed(url), url)
            self.assertTrue(is_refusal_link(url), url)
            self.assertFalse(is_fetch_target(url), url)
        for url in FACTSHEET_URLS:
            self.assertTrue(is_citation_allowed(url), url)
            self.assertFalse(is_fetch_target(url), url)

    def test_amc_scheme_pages_are_not_fetch_targets(self) -> None:
        scheme_pages = [
            "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct",
            "https://www.icicipruamc.com/mutual-fund/equity-funds/icici-prudential-flexicap-fund/1822",
        ]
        for url in scheme_pages:
            self.assertFalse(is_fetch_target(url), url)

    def test_settings_allow_groww_for_the_ten_scheme_urls(self) -> None:
        settings = get_settings()
        self.assertIn("groww.in", settings.citation_allowlist)
        self.assertIn("camsonline.com", settings.citation_allowlist)
        self.assertFalse(settings.strict_structured_only)
        self.assertEqual(settings.top_k, 4)
        self.assertEqual(settings.chunk_min_tokens, 1)
        self.assertEqual(settings.chunk_max_tokens, 180)
        self.assertEqual(settings.chunk_soft_max_tokens, 180)
        self.assertEqual(settings.chunk_overlap_tokens, 0)

    def test_chunk_window_validation(self) -> None:
        base = get_settings().model_dump()
        with self.assertRaises(ValidationError):
            Settings(**{**base, "chunk_min_tokens": 500, "chunk_max_tokens": 400})
        with self.assertRaises(ValidationError):
            Settings(**{**base, "chunk_max_tokens": 900})
        with self.assertRaises(ValidationError):
            Settings(**{**base, "chunk_soft_max_tokens": 40, "chunk_overlap_tokens": 40})
        Settings(**{**base, "chunk_min_tokens": 40, "chunk_max_tokens": 300})

    def test_yaml_defaults_to_groq_gpt_oss(self) -> None:
        # Clear env overrides so config.yaml values are what we assert.
        settings = load_settings(
            {
                "LLM_API_KEY": "",
                "GROQ_API_KEY": "",
                "LLM_MODEL": "",
                "LLM_BASE_URL": "",
                "LLM_MAX_TOKENS_ANSWER": "",
                "LLM_MAX_TOKENS_CLASSIFY": "",
                "LLM_REASONING_EFFORT": "",
                "TOP_K": "",
            }
        )
        self.assertEqual(settings.llm_model, "openai/gpt-oss-120b")
        self.assertEqual(settings.llm_base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(settings.llm_max_tokens_answer, 96)
        self.assertEqual(settings.llm_max_tokens_classify, 8)
        self.assertEqual(settings.llm_reasoning_effort, "low")

    def test_environment_can_override_model_and_top_k(self) -> None:
        settings = load_settings(
            {
                "LLM_MODEL": "openai/gpt-oss-20b",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                "EMBEDDING_MODEL": "sentence-transformers/all-MiniLM-L6-v2",
                "TOP_K": "3",
                "LLM_API_KEY": "",
            }
        )
        self.assertEqual(settings.llm_model, "openai/gpt-oss-20b")
        self.assertEqual(settings.embedding_model, "sentence-transformers/all-MiniLM-L6-v2")
        self.assertEqual(settings.top_k, 3)
        self.assertIsNone(settings.llm_api_key)


class SchemeRecordTests(unittest.TestCase):
    def test_missing_source_url_fails(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            SchemeRecord.model_validate(
                {
                    "scheme_id": "hdfc-mid-cap-fund-direct-growth",
                    "scheme_name": "HDFC Mid Cap Fund Direct Growth",
                    "amc": "HDFC",
                    "category": "Mid Cap",
                    "last_updated": "2026-12-01",
                }
            )
        self.assertIn("source_url", str(raised.exception))

    def test_missing_last_updated_fails(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            SchemeRecord.model_validate(
                {
                    "scheme_id": "hdfc-mid-cap-fund-direct-growth",
                    "scheme_name": "HDFC Mid Cap Fund Direct Growth",
                    "amc": "HDFC",
                    "category": "Mid Cap",
                    "source_url": SCHEME_SOURCE_URLS[0],
                }
            )
        self.assertIn("last_updated", str(raised.exception))

    def test_in_scope_groww_source_url_is_accepted(self) -> None:
        record = SchemeRecord(
            scheme_id="hdfc-mid-cap-fund-direct-growth",
            scheme_name="HDFC Mid Cap Fund Direct Growth",
            amc="HDFC",
            category="Mid Cap",
            source_url=SCHEME_SOURCE_URLS[0],
            last_updated=date(2026, 12, 1),
        )
        self.assertEqual(str(record.source_url).rstrip("/"), SCHEME_SOURCE_URLS[0])

    def test_expanded_scheme_facts_default_to_null(self) -> None:
        facts = SchemeFacts()
        for name in (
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
        ):
            self.assertIsNone(getattr(facts, name), name)

    def test_other_groww_path_and_amc_scheme_page_fail(self) -> None:
        for source_url in (
            "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-growth",
            "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct",
            HDFC_FACTSHEET_URL,
        ):
            with self.assertRaises(ValidationError):
                SchemeRecord(
                    scheme_id="hdfc-mid-cap-fund-direct-growth",
                    scheme_name="HDFC Mid Cap Fund Direct Growth",
                    amc="HDFC",
                    category="Mid Cap",
                    source_url=source_url,
                    last_updated=date(2026, 12, 1),
                )


class AnswerContractTests(unittest.TestCase):
    def test_three_sentences_and_one_groww_source(self) -> None:
        answer = Answer(
            body="The expense ratio is 0.76%. The figure is taken from the scheme page. It applies to the direct plan.",
            source_url=SCHEME_SOURCE_URLS[0],
            last_updated=date(2026, 12, 1),
        )
        self.assertEqual(
            last_updated_footer(answer.last_updated.isoformat()),
            "Last updated from sources: 2026-12-01",
        )
        self.assertEqual(DISCLAIMER, "Facts-only. No investment advice.")

    def test_refusal_education_url_is_a_valid_answer_citation(self) -> None:
        answer = Answer(
            body="I can only share factual information from the indexed scheme pages.",
            source_url=AMFI_EDUCATION_URL,
            last_updated=date(2026, 12, 1),
        )
        self.assertTrue(is_citation_allowed(str(answer.source_url)))

    def test_four_sentences_fail(self) -> None:
        with self.assertRaises(ValidationError):
            Answer(
                body="One. Two. Three. Four.",
                source_url="https://www.amfiindia.com/investor",
                last_updated=date(2026, 12, 1),
            )

    def test_second_url_in_the_body_fails(self) -> None:
        with self.assertRaises(ValidationError):
            Answer(
                body="See also https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth for this fact.",
                source_url=SCHEME_SOURCE_URLS[0],
                last_updated=date(2026, 12, 1),
            )


class IntentContractTests(unittest.TestCase):
    def test_classifier_labels_exclude_factual_process(self) -> None:
        self.assertNotIn("factual_process", CLASSIFIER_LABELS)
        self.assertEqual(
            set(CLASSIFIER_LABELS),
            {"factual_scheme", "advisory", "performance", "out_of_scope"},
        )


if __name__ == "__main__":
    unittest.main()
