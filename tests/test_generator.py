"""Task 2.5: constrained generator — structured templates, LLM, extractive fallback. Offline."""

from __future__ import annotations

import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from src.common.config import ROOT
from src.common.schemas import sentence_count
from src.rag.fields import STRUCTURED_FIELDS
from src.rag.generator import (
    REFUSAL_PROMPTS,
    Generator,
    extractive_answer,
    render_structured,
)
from src.rag.llm import load_prompt
from src.rag.models import Evidence, EvidenceChunk
from tests.rag_helpers import FakeLLM, HDFC_LARGE, HDFC_MID, groww_url

DAY = date(2026, 12, 4)
URL = groww_url(HDFC_MID)
NAME = "HDFC Mid Cap Fund Direct Growth"
_HTTP = re.compile(r"https?://", re.IGNORECASE)
_DIGIT = re.compile(r"\d")


def structured(
    field: str,
    value: str | None,
    *,
    published: bool = True,
    name: str = NAME,
    url: str = URL,
) -> Evidence:
    return Evidence(
        mode="structured",
        source_url=url,
        last_updated=DAY,
        scheme_id=HDFC_MID,
        scheme_name=name,
        field=field,
        value=value,
        published=published,
    )


def chunk(
    content: str,
    *,
    fact_type: str = "holdings",
    scheme_id: str = HDFC_LARGE,
    chunk_id: str | None = None,
) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=chunk_id or f"{scheme_id}__{fact_type}",
        fact_type=fact_type,
        content=content,
        source_url=groww_url(scheme_id),
        last_updated=DAY,
        scheme_id=scheme_id,
        document_id=scheme_id,
    )


def vector_evidence(*chunks: EvidenceChunk) -> Evidence:
    first = chunks[0]
    return Evidence(
        mode="vector",
        source_url=first.source_url,
        last_updated=DAY,
        scheme_id=first.scheme_id,
        scheme_name="HDFC Large Cap Fund Direct Growth",
        chunks=chunks,
    )


class StructuredTemplateTests(unittest.TestCase):
    def test_templates_cover_every_structured_field(self) -> None:
        samples = {
            "expense_ratio": "0.59% (Exclusive of GST & statutory charges)",
            "exit_load": "1% if redeemed within 1 year",
            "stamp_duty": "0.005% (from July 1st, 2020)",
            "tax_implication": (
                "If you redeem within one year, returns are taxed at 20%. "
                "If you redeem after one year, returns exceeding Rs 1.25 lakh in a financial year "
                "are taxed at 12.5%"
            ),
            "min_sip": "₹100",
            "min_lumpsum": "₹100",
            "min_lumpsum_additional": "₹100",
            "riskometer": "Very High",
            "benchmark": "NIFTY Midcap 150 Total Return Index",
            "investment_objective": (
                "The scheme seeks to provide long-term capital appreciation/income by investing "
                "predominantly in Mid-Cap companies"
            ),
            "fund_managers": "Chirag Setalvad, Dhruv Muchhal",
            "aum": "₹1,00,687.07 Cr",
            "nav": "₹231.18 (as of 03 Dec '26)",
            "rta": "Cams; enq_h@camsonline.com",
            "amc_contact": "Phone 022 – 66316333",
            "lock_in": "N/A",
        }
        self.assertEqual(set(samples), set(STRUCTURED_FIELDS))
        for field, value in samples.items():
            with self.subTest(field=field):
                body = render_structured(structured(field, value))
                self.assertTrue(1 <= sentence_count(body) <= 3, body)
                self.assertNotRegex(body, _HTTP)
                self.assertIn(value.rstrip("."), body)

    def test_missing_field_says_not_published_on_groww(self) -> None:
        body = render_structured(structured("lock_in", None, published=False))
        self.assertEqual(
            body,
            "The lock-in period for HDFC Mid Cap Fund Direct Growth is not published on the Groww page.",
        )
        self.assertNotIn("ELSS", body)

    def test_label_prefixes_are_stripped_from_values(self) -> None:
        body = render_structured(
            structured("stamp_duty", "Stamp duty on investment: 0.005% (from July 1st, 2020)")
        )
        self.assertEqual(
            body,
            "The stamp duty on investment for HDFC Mid Cap Fund Direct Growth is 0.005% (from July 1st, 2020).",
        )
        self.assertNotIn("Stamp duty on investment:", body)

    def test_generate_structured_never_calls_llm(self) -> None:
        llm = FakeLLM("should not be used")
        candidate = Generator(llm).generate(
            "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
            structured("expense_ratio", "0.59%"),
        )
        self.assertEqual(llm.calls, [])
        self.assertEqual(
            candidate.body,
            "The expense ratio of HDFC Mid Cap Fund Direct Growth is 0.59%.",
        )
        self.assertEqual(candidate.source_url, URL)


class ChunkAnswerTests(unittest.TestCase):
    HOLDINGS = (
        "Holdings: ICICI Bank Ltd 10.30%; Bharti Airtel Ltd 7.23%; "
        "HDFC Bank Ltd 7.17%; Kotak Mahindra Bank Ltd 6.70%."
    )
    SUMMARY = (
        "HDFC Large Cap Fund Direct Growth (HDFC): expense ratio 0.98%; "
        "exit load 1% if redeemed within 1 year; minimum SIP ₹100."
    )

    def test_llm_path_uses_answer_system_and_temperature_zero_client(self) -> None:
        llm = FakeLLM("Top holdings include ICICI Bank Ltd and Bharti Airtel Ltd.")
        generator = Generator(llm)
        evidence = vector_evidence(chunk(self.HOLDINGS))
        candidate = generator.generate(
            "What are the top holdings of HDFC Large Cap Fund Direct Growth?",
            evidence,
        )
        self.assertEqual(candidate.body, "Top holdings include ICICI Bank Ltd and Bharti Airtel Ltd.")
        self.assertEqual(len(llm.calls), 1)
        system, user = llm.calls[0]
        self.assertEqual(system, load_prompt("answer_system.txt"))
        self.assertIn(self.HOLDINGS, user)
        self.assertIn("top holdings", user.lower())
        self.assertNotRegex(candidate.body, _HTTP)

    def test_validation_error_is_passed_back_to_the_model(self) -> None:
        llm = FakeLLM("Holdings include ICICI Bank Ltd.")
        Generator(llm).generate(
            "What are the top holdings?",
            vector_evidence(chunk(self.HOLDINGS)),
            validation_error="advisory wording",
        )
        self.assertIn("advisory wording", llm.calls[0][1])
        self.assertIn("≤3 sentences", llm.calls[0][1])

    def test_no_llm_falls_back_to_extractive_copy(self) -> None:
        candidate = Generator(None).generate(
            "What are the top holdings of HDFC Large Cap Fund Direct Growth?",
            vector_evidence(chunk(self.HOLDINGS)),
        )
        self.assertIn("ICICI Bank Ltd 10.30%", candidate.body)
        self.assertTrue(1 <= sentence_count(candidate.body) <= 3)

    def test_llm_failure_falls_back_to_extractive_copy(self) -> None:
        class Broken:
            def complete(self, system: str, user: str, *, max_tokens: int | None = None) -> str:
                raise RuntimeError("down")

        candidate = Generator(Broken()).generate(  # type: ignore[arg-type]
            "What are the top holdings of HDFC Large Cap Fund Direct Growth?",
            vector_evidence(chunk(self.HOLDINGS)),
        )
        self.assertIn("ICICI Bank Ltd", candidate.body)

    def test_extractive_prefers_scheme_summary_for_descriptive_evidence(self) -> None:
        body = extractive_answer(
            "Tell me about HDFC Large Cap Fund Direct Growth",
            (
                chunk(self.HOLDINGS, fact_type="holdings"),
                chunk(self.SUMMARY, fact_type="scheme_summary"),
            ),
        )
        self.assertIn("expense ratio 0.98%", body)
        self.assertNotIn("ICICI Bank", body)

    def test_empty_chunks_yield_empty_extractive_body(self) -> None:
        self.assertEqual(extractive_answer("anything", ()), "")


class PromptContractTests(unittest.TestCase):
    def test_required_prompt_files_exist(self) -> None:
        prompts = ROOT / "prompts"
        required = ("answer_system.txt", *REFUSAL_PROMPTS)
        for name in required:
            with self.subTest(name=name):
                path = prompts / name
                self.assertTrue(path.is_file(), path)
                text = path.read_text(encoding="utf-8-sig").strip()
                self.assertTrue(text)
                self.assertNotRegex(text, _HTTP)
                # Refusal bodies are user-facing (≤3 sentences). answer_system is instructions.
                if name in REFUSAL_PROMPTS:
                    self.assertLessEqual(sentence_count(text), 3, text)

    def test_refusal_bodies_are_url_free_and_policy_safe(self) -> None:
        generator = Generator()
        bodies = {name: generator.refusal_body(name) for name in REFUSAL_PROMPTS}
        self.assertIn("not investment advice", bodies["refuse_advisory.txt"].lower())
        self.assertIn("returns", bodies["refuse_performance.txt"].lower())
        self.assertNotRegex(bodies["refuse_performance.txt"], _DIGIT)
        self.assertNotIn("%", bodies["refuse_performance.txt"])
        out = bodies["refuse_out_of_scope.txt"].lower()
        self.assertIn("elss", out)
        self.assertIn("statement", out)
        self.assertIn("pan", bodies["refuse_pii.txt"].lower())
        self.assertIn("verified answer", bodies["refuse_fallback.txt"].lower())

    def test_custom_prompts_dir_is_honoured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts_dir = Path(tmp)
            (prompts_dir / "answer_system.txt").write_text("Use only the fixture context.", encoding="utf-8")
            (prompts_dir / "refuse_fallback.txt").write_text("Fixture fallback body.", encoding="utf-8")
            llm = FakeLLM("From fixture.")
            generator = Generator(llm, prompts_dir=prompts_dir)
            generator.generate("holdings?", vector_evidence(chunk("Holdings: Repo 1%.")))
            self.assertEqual(llm.calls[0][0], "Use only the fixture context.")
            self.assertEqual(generator.refusal_body("refuse_fallback.txt"), "Fixture fallback body.")


if __name__ == "__main__":
    unittest.main()
