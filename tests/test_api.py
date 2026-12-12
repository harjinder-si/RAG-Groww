"""Phase D0: FastAPI ask/health/ready. Offline — no network, no paid LLM."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.app import app, get_orchestrator, require_knowledge_base
from src.common.constants import AMFI_EDUCATION_URL
from src.common.kb import OPERATOR_MESSAGE
from tests.rag_helpers import HDFC_MID, build_orchestrator, groww_url


class ApiEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        app.dependency_overrides[get_orchestrator] = build_orchestrator
        app.dependency_overrides[require_knowledge_base] = lambda: None
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    def test_health(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_ready_when_kb_ok(self) -> None:
        with (
            patch("src.api.app.knowledge_base_status", return_value=None),
            patch("src.api.app.indexed_scheme_count", return_value=10),
            patch("src.api.app.indexed_chunk_count", return_value=170),
        ):
            response = self.client.get("/ready")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"ready": True, "schemes": 10, "chunks": 170, "detail": None},
        )

    def test_ready_when_kb_missing(self) -> None:
        with (
            patch("src.api.app.knowledge_base_status", return_value=OPERATOR_MESSAGE),
            patch("src.api.app.indexed_scheme_count", return_value=0),
            patch("src.api.app.indexed_chunk_count", return_value=0),
        ):
            response = self.client.get("/ready")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["ready"])
        self.assertEqual(body["detail"], OPERATOR_MESSAGE)

    def test_ask_factual_expense_ratio(self) -> None:
        response = self.client.post(
            "/api/ask",
            json={"question": "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["intent"], "factual_scheme")
        self.assertEqual(body["retrieval_mode"], "structured")
        self.assertTrue(body["validated"])
        self.assertIn("0.59% (Exclusive of GST & statutory charges)", body["body"])
        self.assertEqual(body["source_url"], groww_url(HDFC_MID))
        self.assertRegex(body["last_updated"], r"^\d{4}-\d{2}-\d{2}$")

    def test_ask_advisory_returns_amfi(self) -> None:
        response = self.client.post(
            "/api/ask",
            json={"question": "Should I invest in HDFC Mid Cap?"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["intent"], "advisory")
        self.assertEqual(body["retrieval_mode"], "policy")
        self.assertEqual(body["source_url"], AMFI_EDUCATION_URL)

    def test_ask_empty_question_is_400(self) -> None:
        response = self.client.post("/api/ask", json={"question": "   "})
        self.assertEqual(response.status_code, 400)

    def test_ask_when_kb_not_ready_is_503(self) -> None:
        app.dependency_overrides.pop(require_knowledge_base, None)

        def _fail() -> None:
            from fastapi import HTTPException

            raise HTTPException(status_code=503, detail=OPERATOR_MESSAGE)

        app.dependency_overrides[require_knowledge_base] = _fail
        response = self.client.post(
            "/api/ask",
            json={"question": "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], OPERATOR_MESSAGE)


class KnowledgeBaseSharedTests(unittest.TestCase):
    def test_missing_facts_message_matches_ui(self) -> None:
        from src.common.config import Settings, get_settings
        from src.common.kb import knowledge_base_status

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "structured").mkdir()
            (root / "vectorstore").mkdir()
            base = get_settings()
            settings = base.model_copy(
                update={
                    "structured_dir": root / "structured",
                    "vectorstore_dir": root / "vectorstore",
                }
            )
            self.assertEqual(knowledge_base_status(settings), OPERATOR_MESSAGE)


if __name__ == "__main__":
    unittest.main()
