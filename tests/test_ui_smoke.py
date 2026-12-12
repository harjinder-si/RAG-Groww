"""Phase 3.5: Streamlit UI smoke checks. Offline — no network, no paid LLM."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.common.config import Settings, get_settings
from src.common.constants import DISCLAIMER
from src.ui.app import (
    EXAMPLE_QUESTIONS,
    KB_EYEBROW,
    KB_HEADLINE,
    OPERATOR_MESSAGE,
    PAGE_TITLE,
    WELCOME_BODY,
    WELCOME_SUBHEAD,
    answer_label,
    ask_question,
    indexed_scheme_count,
    knowledge_base_status,
    turn_from_result,
)
from tests.rag_helpers import (
    HDFC_LARGE,
    HDFC_MID,
    ICICI_FLEXI,
    build_orchestrator,
    groww_url,
)


class UiCopyTests(unittest.TestCase):
    def test_page_title_and_disclaimer(self) -> None:
        self.assertEqual(PAGE_TITLE, "Mutual Fund FAQ Assistant")
        self.assertEqual(DISCLAIMER, "Facts-only. No investment advice.")

    def test_welcome_names_hdfc_and_icici_and_ten_schemes(self) -> None:
        self.assertIn("HDFC", WELCOME_BODY)
        self.assertIn("ICICI Prudential", WELCOME_BODY)
        self.assertIn("ten", WELCOME_BODY.lower())
        self.assertIn("Groww", WELCOME_SUBHEAD)
        self.assertIn("HDFC", WELCOME_SUBHEAD)
        self.assertIn("ICICI Prudential", WELCOME_SUBHEAD)
        self.assertEqual(KB_EYEBROW, "SCHEME KNOWLEDGE BASE")
        self.assertIn("indexed scheme", KB_HEADLINE.lower())

    def test_three_structured_example_questions(self) -> None:
        self.assertEqual(len(EXAMPLE_QUESTIONS), 3)
        self.assertEqual(
            EXAMPLE_QUESTIONS[0],
            "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
        )
        self.assertEqual(
            EXAMPLE_QUESTIONS[1],
            "What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?",
        )
        self.assertEqual(
            EXAMPLE_QUESTIONS[2],
            "What is the riskometer classification of HDFC Large Cap Fund Direct Growth?",
        )


class KnowledgeBaseStatusTests(unittest.TestCase):
    def _settings(self, root: Path) -> Settings:
        base = get_settings()
        return base.model_copy(
            update={
                "structured_dir": root / "structured",
                "vectorstore_dir": root / "vectorstore",
            }
        )

    def test_missing_facts_returns_operator_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "structured").mkdir()
            (root / "vectorstore").mkdir()
            message = knowledge_base_status(self._settings(root))
            self.assertEqual(message, OPERATOR_MESSAGE)

    def test_empty_facts_returns_operator_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            structured = root / "structured"
            structured.mkdir()
            (root / "vectorstore").mkdir()
            (structured / "scheme_facts.json").write_text("[]\n", encoding="utf-8")
            message = knowledge_base_status(self._settings(root))
            self.assertEqual(message, OPERATOR_MESSAGE)

    def test_live_repo_knowledge_base_is_ready(self) -> None:
        self.assertIsNone(knowledge_base_status())
        self.assertEqual(indexed_scheme_count(), 10)


class ExampleAnswerPathTests(unittest.TestCase):
    """UI examples must hit structured Groww citations (same path the Streamlit layer uses)."""

    def setUp(self) -> None:
        self.orchestrator = build_orchestrator()

    def test_three_examples_use_structured_groww_citations(self) -> None:
        expected = {
            EXAMPLE_QUESTIONS[0]: (
                "0.59% (Exclusive of GST & statutory charges)",
                groww_url(HDFC_MID),
            ),
            EXAMPLE_QUESTIONS[1]: ("1%", groww_url(ICICI_FLEXI)),
            EXAMPLE_QUESTIONS[2]: ("Very High", groww_url(HDFC_LARGE)),
        }
        for question, (snippet, url) in expected.items():
            with self.subTest(question=question):
                result = ask_question(self.orchestrator, question)
                self.assertEqual(result.intent, "factual_scheme")
                self.assertEqual(result.retrieval_mode, "structured")
                self.assertTrue(result.validated)
                self.assertIn(snippet, result.answer.body)
                self.assertEqual(str(result.answer.source_url), url)
                turn = turn_from_result(result)
                self.assertEqual(turn.label, "Factual Answer")
                self.assertNotIn("chunk_id", turn.text)
                self.assertNotIn("similarity", turn.text.lower())

    def test_holdings_uses_exact_chunk_not_benchmark(self) -> None:
        result = ask_question(
            self.orchestrator,
            "What are the top holdings of HDFC Large Cap Fund Direct Growth?",
        )
        self.assertEqual(result.intent, "factual_scheme")
        self.assertEqual(result.retrieval_mode, "vector")
        body = result.answer.body.lower()
        self.assertNotIn("nifty 100", body)
        self.assertEqual(str(result.answer.source_url), groww_url(HDFC_LARGE))

    def test_advisory_and_performance_never_quote_return_numbers_from_index(self) -> None:
        advisory = ask_question(self.orchestrator, "Should I invest in HDFC Mid Cap Fund Direct Growth?")
        self.assertEqual(advisory.intent, "advisory")
        self.assertEqual(advisory.retrieval_mode, "policy")
        self.assertEqual(answer_label(advisory.intent), "Refusal")

        performance = ask_question(
            self.orchestrator,
            "What is the 5-year return of HDFC Mid Cap Fund Direct Growth?",
        )
        self.assertEqual(performance.intent, "performance")
        self.assertEqual(performance.retrieval_mode, "policy")
        self.assertNotRegex(performance.answer.body, r"\d+(\.\d+)?\s*%")
        self.assertEqual(answer_label(performance.intent), "Performance Redirect")


class StreamlitAppSmokeTests(unittest.TestCase):
    """Exercise the Streamlit script with a fake orchestrator (no MiniLM download)."""

    def test_home_shows_disclaimer_welcome_and_examples(self) -> None:
        from streamlit.testing.v1 import AppTest

        orchestrator = build_orchestrator()
        app_path = Path(__file__).resolve().parents[1] / "src" / "ui" / "app.py"
        with (
            patch("src.ui.app.knowledge_base_status", return_value=None),
            patch("src.ui.app.indexed_scheme_count", return_value=10),
            patch("src.ui.app.get_orchestrator", return_value=orchestrator),
        ):
            at = AppTest.from_file(str(app_path), default_timeout=30)
            at.run()

        self.assertFalse(at.exception)
        rendered = "\n".join(_element_text(at))
        self.assertIn(DISCLAIMER, rendered)
        self.assertIn(KB_EYEBROW, rendered)
        self.assertIn(KB_HEADLINE, rendered)
        self.assertIn("HDFC", rendered)
        self.assertIn("ICICI Prudential", rendered)
        for question in EXAMPLE_QUESTIONS:
            self.assertIn(question, rendered)

    def test_example_button_produces_groww_sourced_answer(self) -> None:
        from streamlit.testing.v1 import AppTest

        orchestrator = build_orchestrator()
        app_path = Path(__file__).resolve().parents[1] / "src" / "ui" / "app.py"
        with (
            patch("src.ui.app.knowledge_base_status", return_value=None),
            patch("src.ui.app.indexed_scheme_count", return_value=10),
            patch("src.ui.app.get_orchestrator", return_value=orchestrator),
        ):
            at = AppTest.from_file(str(app_path), default_timeout=30)
            at.run()
            # Click queues the example; the following run answers and rerenders.
            at.button[0].click().run()
            if "0.59%" not in "\n".join(_element_text(at)):
                at.run()

        self.assertFalse(at.exception)
        rendered = "\n".join(_element_text(at))
        self.assertIn("0.59%", rendered)
        self.assertIn("Exclusive of GST", rendered)
        self.assertIn("groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth", rendered)
        self.assertIn("Last updated from sources:", rendered)
        self.assertNotIn("chunk_id", rendered)


def _element_text(at: object) -> list[str]:
    """Collect visible text from AppTest markdown/button/caption widgets."""
    chunks: list[str] = []
    for attr in ("markdown", "button", "caption", "text", "title", "header", "subheader"):
        for item in getattr(at, attr, []):
            value = getattr(item, "value", None)
            label = getattr(item, "label", None)
            if value is not None:
                chunks.append(str(value))
            if label is not None:
                chunks.append(str(label))
    return chunks


if __name__ == "__main__":
    unittest.main()
