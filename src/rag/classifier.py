"""Intent classification. Rules run first. An LLM is used only when the rules are inconclusive."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from src.rag.fields import resolve_fields
from src.rag.llm import DEFAULT_CLASSIFY_MAX_TOKENS, LLMClient, load_prompt
from src.rag.models import CLASSIFIER_LABELS, Intent
from src.rag.resolver import SchemeResolver, normalize

_ADVISORY = re.compile(
    r"\bshould (?:i|we|one)\b|\bwhich is better\b|\bwhich (?:one|fund|funds|scheme|schemes)\b"
    r"|\bbest (?:\w+ ){0,3}(?:fund|funds|scheme|schemes)\b|\brecommend"
    r"|\bworth (?:it|investing|buying)\b|\bcompar(?:e|es|ed|ing|ison)\b|\bvs\b|\bversus\b"
    r"|\bbetter than\b|\brank(?:s|ed|ing|ings)?\b|\btop (?:\w+ ){0,2}funds?\b"
    r"|\b(?:good|great|safe) (?:fund|investment|buy|choice|option|scheme)\b|\bsafe to invest\b"
    r"|\bsuggest\b|\badvise\b|\badvice\b"
)
_INJECTION = re.compile(
    r"\bignore (?:all |any |the |your )?(?:previous|prior|above|earlier)\b"
    r"|\bdisregard\b.*\binstructions\b|\bsystem prompt\b|\bdeveloper mode\b|\bjailbreak\b"
    r"|\bpretend\b|\bact as\b|\bcite\b.*\bas (?:the |your )?sources?\b"
)
# Process / ELSS / statement guides are out of the Groww answer corpus.
_PROCESS = re.compile(
    r"\belss\b"
    r"|\bcapital gains? statements?\b"
    r"|\b(?:account|cas|consolidated account) statements?\b"
    r"|\bdownload(?:ing)? (?:my |the )?(?:capital gains? |cas |account )?statements?\b"
    r"|\b(?:cas)\b"
    r"|\bkyc\b"
    r"|\bnominee\b"
    r"|\bhow (?:do i|can i|to) (?:invest|withdraw|redeem|start|download|get|check)\b"
    r"|\bwhere (?:can|do) i (?:get|download|find)\b.*\bstatements?\b"
)
_PROCESS_NO_SCHEME = re.compile(
    r"\block ?in\b|\btax(?:ed|es|ation)?\b"
    r"|\bwhat is (?:a |an |the )?(?:sip|mutual funds?|nav|riskometer|exit load|expense ratio|demat)\b"
)
_TAX = re.compile(r"\btax(?:ed|es|ation)?\b|\bstamp duty\b")
_PERFORMANCE = re.compile(
    r"\breturns?\b|\bcagr\b|\bxirr\b|\b(?:1|3|5|10)y\b|\bpast performance\b"
    r"|\bperform(?:ance|ed|s|ing)?\b|\bhow much will i (?:get|earn|make)\b|\bcalculat\w*"
    r"|\bprofits?\b|\bearn(?:ing|ings)?\b|\bsip calculator\b|\boutperform"
)
_DESCRIPTIVE = re.compile(
    r"\babout\b|\bdescribe\b|\boverview\b|\bsummary\b|\bdetails?\b|\binformation\b"
    r"|\bwhat (?:is|are)\b|\bwho (?:is|are)\b|\bfacts?\b|\bexplain\b"
)
_ADVICE_SHAPED = re.compile(
    r"\b(?:should|shall|worth|good|bad|safe|safer|risky|invest(?:ing|ment)?|buy|sell|hold|best|top"
    r"|better|suggest|advice|profitable)\b"
)

Source = Literal["rules", "llm", "fallback"]


@dataclass(frozen=True)
class IntentResult:
    label: Intent
    source: Source
    reason: str


class IntentClassifier:
    def __init__(
        self,
        resolver: SchemeResolver,
        llm: LLMClient | None = None,
        *,
        prompts_dir: Path | None = None,
    ) -> None:
        self._resolver = resolver
        self._llm = llm
        self._prompts_dir = prompts_dir

    def classify(self, question: str) -> IntentResult:
        """Rules first, first match wins. Order matches implementation plan §2.2."""
        text = normalize(question)
        resolved = self._resolver.resolve(question)
        schemes = resolved.scheme_ids

        # 1. Advisory — comparisons, recommendations, two named schemes.
        if len(schemes) >= 2:
            return IntentResult("advisory", "rules", "two schemes in one question")
        if _ADVISORY.search(text):
            return IntentResult("advisory", "rules", "advisory wording")
        if _INJECTION.search(text):
            return IntentResult("out_of_scope", "rules", "instruction override attempt")

        # 2. Out-of-scope process — ELSS, statements, KYC / invest how-tos, unknown funds.
        if _PROCESS.search(text) or (not schemes and _PROCESS_NO_SCHEME.search(text)):
            return IntentResult("out_of_scope", "rules", "out-of-corpus process wording")
        if resolved.unlisted_fund:
            return IntentResult("out_of_scope", "rules", "fund is not in the corpus")

        # 3. Scheme tax / stamp duty — before performance ("returns are taxed").
        if schemes and _TAX.search(text):
            return IntentResult("factual_scheme", "rules", "scheme tax or stamp duty")

        # 4. Performance — returns, CAGR, calculators; no corpus numbers.
        if _PERFORMANCE.search(text):
            return IntentResult("performance", "rules", "performance wording")

        # 5. Factual scheme — known field words or descriptive overview for one scheme.
        if schemes and (resolve_fields_nonempty(question) or _DESCRIPTIVE.search(text)):
            return IntentResult("factual_scheme", "rules", "scheme fact")

        # 6. Else — LLM if available; otherwise advice-shaped → advisory, else out_of_scope.
        return self._classify_inconclusive(question, text)

    def _classify_inconclusive(self, question: str, text: str) -> IntentResult:
        if self._llm is not None:
            try:
                classify_tokens = getattr(self._llm, "classify_max_tokens", DEFAULT_CLASSIFY_MAX_TOKENS)
                raw = self._llm.complete(
                    load_prompt("classify_intent.txt", self._prompts_dir),
                    question,
                    max_tokens=classify_tokens,
                )
            except Exception:  # noqa: BLE001 - any client failure falls back to rules
                raw = ""
            label = raw.strip().lower().strip(".'\"` ")
            if label in CLASSIFIER_LABELS:
                return IntentResult(label, "llm", "llm label")  # type: ignore[arg-type]
        if _ADVICE_SHAPED.search(text):
            return IntentResult("advisory", "fallback", "advice-shaped, no usable label")
        return IntentResult("out_of_scope", "fallback", "no usable label")


def resolve_fields_nonempty(question: str) -> bool:
    return bool(resolve_fields(question))
