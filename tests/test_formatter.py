"""Task 2.6: answer validation, citation allowlist, retry, fallback, and display. Offline."""

from __future__ import annotations

import re
import unittest
from datetime import date

from src.common.constants import (
    AMFI_EDUCATION_URL,
    CAMS_URL,
    ELSS_URL,
    HDFC_FACTSHEET_URL,
    SEBI_EDUCATION_URL,
)
from src.rag.formatter import (
    AnswerRejected,
    format_answer,
    strip_trailer,
    validate_and_format,
    validate_candidate,
)
from src.rag.models import Candidate
from tests.rag_helpers import HDFC_MID, groww_url

URL = groww_url(HDFC_MID)
OTHER = groww_url("hdfc-small-cap-fund-direct-growth")
DAY = date(2026, 12, 4)
FALLBACK = Candidate(
    "I could not produce a verified answer from my sources for this question. "
    "The link below is the official investor education page.",
    AMFI_EDUCATION_URL,
    DAY,
)
_FOOTER = re.compile(r"^Last updated from sources: (\d{4}-\d{2}-\d{2})$")
_HTTP = re.compile(r"https?://\S+")


def candidate(body: str, url: str = URL) -> Candidate:
    return Candidate(body, url, DAY)


class StripTrailerTests(unittest.TestCase):
    def test_trailing_source_and_date_lines_are_removed(self) -> None:
        body = "It is 0.59%.\n\nSource: https://groww.in/x\nLast updated from sources: 2026-01-01"
        self.assertEqual(strip_trailer(body), "It is 0.59%.")
        self.assertEqual(
            strip_trailer("It is 0.59%.\nLast updated from sources: 2026-01-01"),
            "It is 0.59%.",
        )

    def test_markdown_and_sources_variants_are_stripped(self) -> None:
        self.assertEqual(strip_trailer("It is 0.59%.\n\n**Source:** https://x"), "It is 0.59%.")
        self.assertEqual(strip_trailer("It is 0.59%.\nSources: https://x"), "It is 0.59%.")

    def test_plain_body_is_unchanged(self) -> None:
        self.assertEqual(strip_trailer("The exit load is 1%."), "The exit load is 1%.")


class ValidateTests(unittest.TestCase):
    def test_valid_candidate_passes_and_trailer_is_ignored(self) -> None:
        answer = validate_candidate(candidate("It is 0.59%.\nSource: x"), [URL])
        self.assertEqual(answer.body, "It is 0.59%.")
        self.assertEqual(str(answer.source_url), URL)
        self.assertEqual(answer.last_updated, DAY)

    def test_decimals_are_not_sentence_boundaries(self) -> None:
        validate_candidate(candidate("The ratio is 0.59%. The load is 1.5%. Both apply."), [URL])

    def test_three_sentences_pass_four_are_rejected(self) -> None:
        validate_candidate(candidate("One. Two. Three."), [URL])
        with self.assertRaises(AnswerRejected):
            validate_candidate(candidate("One. Two. Three. Four."), [URL])

    def test_url_in_body_is_rejected(self) -> None:
        with self.assertRaises(AnswerRejected):
            validate_candidate(candidate("See https://groww.in/x for it."), [URL])

    def test_citation_must_be_in_the_allowed_evidence_set(self) -> None:
        with self.assertRaises(AnswerRejected) as caught:
            validate_candidate(candidate("It is 1%.", OTHER), [URL])
        self.assertIn("citation", str(caught.exception).lower())

    def test_amc_scheme_page_or_other_groww_page_is_rejected(self) -> None:
        for bad in (
            "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap",
            "https://groww.in/stocks/x",
            "https://groww.in/mutual-funds/some-other-fund",
        ):
            with self.subTest(url=bad), self.assertRaises(AnswerRejected):
                validate_candidate(candidate("It is 1%.", bad), [bad])

    def test_policy_and_performance_citations_are_accepted(self) -> None:
        cases = {
            AMFI_EDUCATION_URL: "I can only share factual information, not advice.",
            SEBI_EDUCATION_URL: "Please do not share personal identifiers such as PAN.",
            ELSS_URL: "That topic is outside the indexed Groww scheme pages this assistant covers.",
            CAMS_URL: "That topic is outside the indexed Groww scheme pages this assistant covers.",
            HDFC_FACTSHEET_URL: (
                "I cannot calculate or compare scheme returns, and I do not quote past performance."
            ),
        }
        for url, body in cases.items():
            with self.subTest(url=url):
                answer = validate_candidate(candidate(body, url), [url])
                self.assertEqual(str(answer.source_url), url)

    def test_advisory_wording_is_rejected(self) -> None:
        phrases = (
            "You should buy this fund.",
            "I recommend this scheme.",
            "This is better than the other fund.",
            "This is the best fund for you.",
            "Buy now while the NAV is low.",
        )
        for body in phrases:
            with self.subTest(body=body), self.assertRaises(AnswerRejected) as caught:
                validate_candidate(candidate(body), [URL])
            self.assertIn("advisory", str(caught.exception))

    def test_empty_body_is_rejected(self) -> None:
        with self.assertRaises(AnswerRejected):
            validate_candidate(candidate("   "), [URL])


class ValidateAndFormatTests(unittest.TestCase):
    def test_display_block(self) -> None:
        result = validate_and_format(candidate("It is 0.59%."), allowed_urls=[URL], fallback=FALLBACK)
        self.assertTrue(result.validated)
        self.assertFalse(result.used_fallback)
        self.assertEqual(
            result.formatted_text,
            f"It is 0.59%.\n\nSource: {URL}\nLast updated from sources: 2026-12-04",
        )
        self.assertEqual(format_answer(result.answer), result.formatted_text)
        lines = result.formatted_text.splitlines()
        self.assertEqual(lines[-2], f"Source: {URL}")
        match = _FOOTER.match(lines[-1])
        self.assertIsNotNone(match)
        date.fromisoformat(match.group(1))  # type: ignore[union-attr]
        self.assertEqual(_HTTP.findall(result.formatted_text), [URL])

    def test_retry_gets_the_error_and_can_fix_the_answer(self) -> None:
        errors: list[str] = []

        def retry(error: str) -> Candidate:
            errors.append(error)
            return candidate("It is 0.59%.")

        result = validate_and_format(
            candidate("You should buy this."),
            allowed_urls=[URL],
            fallback=FALLBACK,
            retry=retry,
        )
        self.assertTrue(result.validated)
        self.assertFalse(result.used_fallback)
        self.assertEqual(len(errors), 1)
        self.assertIn("advisory", errors[0])

    def test_second_failure_returns_the_amfi_refusal(self) -> None:
        calls: list[str] = []

        def retry(error: str) -> Candidate:
            calls.append(error)
            return candidate("Still. Too. Many. Sentences.")

        result = validate_and_format(
            candidate("One. Two. Three. Four."),
            allowed_urls=[URL],
            fallback=FALLBACK,
            retry=retry,
        )
        self.assertEqual(len(calls), 1)
        self.assertFalse(result.validated)
        self.assertTrue(result.used_fallback)
        self.assertEqual(str(result.answer.source_url), AMFI_EDUCATION_URL)
        self.assertEqual(_HTTP.findall(result.formatted_text), [AMFI_EDUCATION_URL])

    def test_no_retry_callback_goes_straight_to_fallback(self) -> None:
        result = validate_and_format(candidate(""), allowed_urls=[URL], fallback=FALLBACK)
        self.assertTrue(result.used_fallback)
        self.assertFalse(result.validated)

    def test_bad_fallback_uses_hard_safe_refusal(self) -> None:
        bad_fallback = Candidate("You should buy this.", "https://example.com/not-allowed", DAY)
        result = validate_and_format(
            candidate("One. Two. Three. Four."),
            allowed_urls=[URL],
            fallback=bad_fallback,
        )
        self.assertTrue(result.used_fallback)
        self.assertFalse(result.validated)
        self.assertEqual(str(result.answer.source_url), AMFI_EDUCATION_URL)
        self.assertNotIn("you should", result.answer.body.lower())


if __name__ == "__main__":
    unittest.main()
