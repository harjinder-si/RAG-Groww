"""Stateless query path (task 2.7): raw question in, validated answer out.

`ask(question)` order (implementation-plan §2.7):
1. Reject empty input.
2. PII block → SEBI education URL; never echo the matched value.
3. `advisory` → AMFI education URL.
4. `performance` → AMC portal / factsheet / Groww URL; zero return figures;
   never read the vector index for numbers.
5. `out_of_scope` → AMFI / SEBI / CAMS as appropriate
   (ELSS → SEBI ELSS page; statements → AMFI).
6. `factual_scheme` → resolve/retrieve → generate → validate/format.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from src.common.config import Settings, get_settings
from src.common.constants import (
    AMFI_EDUCATION_URL,
    ELSS_URL,
    HDFC_FACTSHEET_URL,
    SEBI_EDUCATION_URL,
)
from src.common.schemas import Answer
from src.rag.classifier import IntentClassifier
from src.rag.formatter import validate_and_format
from src.rag.generator import Generator
from src.rag.guardrails import check_pii
from src.rag.llm import LLMClient, build_llm_client, load_prompt
from src.rag.models import Candidate, Intent, RetrievalMode
from src.rag.resolver import contains_phrase, normalize
from src.rag.retriever import Retriever

_UNSET = object()

_ELSS = re.compile(r"\belss\b")
_STATEMENT = re.compile(
    r"\bcapital gains?\b|\b(?:account|cas|consolidated account) statements?\b"
    r"|\bdownload(?:ing)? (?:my |the )?(?:capital gains? |cas |account )?statements?\b"
    r"|\b(?:cas)\b"
)


@dataclass(frozen=True)
class AskResult:
    intent: Intent
    answer: Answer
    formatted_text: str
    retrieval_mode: RetrievalMode
    validated: bool


class Orchestrator:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        retriever: Retriever | None = None,
        llm: LLMClient | None | object = _UNSET,
        prompts_dir: Path | None = None,
    ) -> None:
        self.settings = settings if settings is not None else get_settings()
        self.retriever = retriever or Retriever(self.settings)
        client = build_llm_client(self.settings) if llm is _UNSET else llm
        self._prompts_dir = prompts_dir
        self.classifier = IntentClassifier(
            self.retriever.resolver,
            client,  # type: ignore[arg-type]
            prompts_dir=prompts_dir,
        )
        self.generator = Generator(client, prompts_dir=prompts_dir)  # type: ignore[arg-type]

    def ask(self, question: str) -> AskResult:
        # 1. Reject empty input.
        text = (question or "").strip()
        if not text:
            raise ValueError("question is empty")

        # 2. Guardrails first. Category only — never store or echo the matched value.
        if check_pii(text).blocked:
            return self._policy("pii_sensitive", "refuse_pii.txt", SEBI_EDUCATION_URL)

        intent = self.classifier.classify(text).label

        # 3. Advisory refusal — no pick, no comparison answer.
        if intent == "advisory":
            return self._policy(intent, "refuse_advisory.txt", AMFI_EDUCATION_URL)

        # 4. Performance redirect — factsheet / portal / Groww; never retrieve numbers.
        if intent == "performance":
            return self._performance(text)

        # 5. Out-of-scope refusal (ELSS, statements, unknown funds, etc.).
        if intent == "out_of_scope":
            return self._policy(intent, "refuse_out_of_scope.txt", self._out_of_scope_url(text))

        # 6. Factual only: resolve → retrieve → generate → validate.
        if intent != "factual_scheme":
            return self._policy("out_of_scope", "refuse_out_of_scope.txt", AMFI_EDUCATION_URL)

        evidence = self.retriever.retrieve(text, intent)
        if evidence is None:
            return self._policy("out_of_scope", "refuse_out_of_scope.txt", self._out_of_scope_url(text))

        candidate = self.generator.generate(text, evidence)
        checked = validate_and_format(
            candidate,
            allowed_urls=[evidence.source_url],
            fallback=self._candidate("refuse_fallback.txt", AMFI_EDUCATION_URL),
            retry=lambda error: self.generator.generate(text, evidence, validation_error=error),
        )
        mode: RetrievalMode = "policy" if checked.used_fallback else evidence.mode
        return AskResult(intent, checked.answer, checked.formatted_text, mode, checked.validated)

    # ---- policy answers -----------------------------------------------------------------

    def _performance(self, question: str) -> AskResult:
        """Link to factsheet / Groww; quote no figures. Never reads the vector index."""
        scheme_id = self.retriever.resolver.resolve(question).single
        url = self.retriever.factsheet_url(scheme_id) if scheme_id else None
        if url is None and scheme_id is not None:
            # Named in-corpus scheme without a configured portal → its Groww page.
            url = self._groww_url(scheme_id)
        if url is None:
            named_hdfc = contains_phrase(normalize(question), "hdfc")
            url = HDFC_FACTSHEET_URL if named_hdfc else AMFI_EDUCATION_URL
        updated = self.retriever.last_updated(scheme_id) if scheme_id else None
        return self._policy("performance", "refuse_performance.txt", url, updated)

    def _groww_url(self, scheme_id: str) -> str | None:
        for scheme in self.retriever.registry.schemes:
            if scheme.scheme_id == scheme_id and scheme.source_url is not None:
                return str(scheme.source_url)
        return None

    def _out_of_scope_url(self, question: str) -> str:
        """ELSS → SEBI ELSS page; statement / CAS → AMFI; otherwise AMFI education."""
        text = normalize(question)
        if _ELSS.search(text):
            return ELSS_URL
        if _STATEMENT.search(text):
            return AMFI_EDUCATION_URL
        return AMFI_EDUCATION_URL

    def _candidate(self, prompt: str, url: str, updated: date | None = None) -> Candidate:
        return Candidate(
            body=load_prompt(prompt, self._prompts_dir),
            source_url=url,
            last_updated=updated or self.retriever.latest_update(),
        )

    def _policy(
        self,
        intent: Intent,
        prompt: str,
        url: str,
        updated: date | None = None,
    ) -> AskResult:
        candidate = self._candidate(prompt, url, updated)
        checked = validate_and_format(
            candidate,
            allowed_urls=[url],
            fallback=self._candidate("refuse_fallback.txt", AMFI_EDUCATION_URL),
        )
        return AskResult(intent, checked.answer, checked.formatted_text, "policy", checked.validated)
