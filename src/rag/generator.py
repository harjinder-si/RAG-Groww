"""Answer bodies. Structured hits render from templates. Chunk answers use an LLM or copy text."""

from __future__ import annotations

import re
from pathlib import Path

from src.common.schemas import split_sentences, truncate_sentences
from src.rag.fields import FIELD_LABELS, STRUCTURED_FIELDS
from src.rag.llm import LLMClient, load_prompt
from src.rag.models import Candidate, Evidence, EvidenceChunk
from src.rag.resolver import normalize

# Every SchemeFacts key that the retriever can return as structured evidence.
_STRUCTURED_TEMPLATES: dict[str, str] = {
    "expense_ratio": "The expense ratio of {name} is {value}.",
    "exit_load": "The exit load of {name} is {value}.",
    "min_sip": "The minimum SIP for {name} is {value}.",
    "min_lumpsum": "The minimum lumpsum investment for {name} is {value}.",
    "min_lumpsum_additional": "The minimum for 2nd investment in {name} is {value}.",
    "riskometer": "The riskometer classification of {name} is {value}.",
    "benchmark": "The benchmark of {name} is {value}.",
    "lock_in": "The lock-in period of {name} is {value}.",
    "stamp_duty": "The stamp duty on investment for {name} is {value}.",
    "tax_implication": "{name}: {value}",
    "investment_objective": "The investment objective of {name} is {value}.",
    "fund_managers": "The fund managers of {name} are {value}.",
    "aum": "The fund size (AUM) of {name} is {value}.",
    "nav": "The NAV of {name} is {value}.",
    "rta": "The registrar and transfer agent for {name} is {value}.",
    "amc_contact": "The AMC contact for {name} is {value}.",
}
assert set(_STRUCTURED_TEMPLATES) == set(STRUCTURED_FIELDS)

# Groww label prefixes that extraction leaves on some scalar values.
_VALUE_LABEL_PREFIX = {
    "stamp_duty": "Stamp duty on investment:",
    "tax_implication": "Tax implication:",
    "investment_objective": "Investment objective:",
    "fund_managers": "Fund managers:",
    "aum": "Fund size (AUM):",
    "nav": "NAV:",
    "rta": "Registrar & Transfer Agent:",
    "amc_contact": "AMC contact:",
}
_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it its me my of on or the this "
    "that to what when where which who why will with you your about tell".split()
)
_LABEL_START = re.compile(r"^[A-Z][\w ]{1,25}:")
_RS_DOT = re.compile(r"\bRs\.\s*(?=\d)")
# Groq TPM/TPD headroom: send at most two short chunks (prefer scheme_summary).
_MAX_CONTEXT_CHUNKS = 2
_MAX_CONTEXT_CHARS = 700

REFUSAL_PROMPTS: tuple[str, ...] = (
    "refuse_advisory.txt",
    "refuse_performance.txt",
    "refuse_out_of_scope.txt",
    "refuse_pii.txt",
    "refuse_fallback.txt",
)


def render_structured(evidence: Evidence) -> str:
    """Template answer for a structured hit. A missing field is stated as not published."""
    name = evidence.scheme_name or "this scheme"
    field = evidence.field or ""
    if not evidence.published or evidence.value is None:
        label = FIELD_LABELS.get(field, "requested detail")
        return f"The {label} for {name} is not published on the Groww page."
    if field not in _STRUCTURED_TEMPLATES:
        raise ValueError(f"no structured template for field {field!r}")
    value = evidence.value.strip()
    prefix = _VALUE_LABEL_PREFIX.get(field)
    if prefix and value.startswith(prefix):
        value = value[len(prefix) :].strip()
    if field != "tax_implication":
        value = value.rstrip(".")
    return _STRUCTURED_TEMPLATES[field].format(name=name, value=value)


class Generator:
    def __init__(self, llm: LLMClient | None = None, *, prompts_dir: Path | None = None) -> None:
        self._llm = llm
        self._prompts_dir = prompts_dir

    def generate(
        self,
        question: str,
        evidence: Evidence,
        *,
        validation_error: str | None = None,
    ) -> Candidate:
        """Build a URL-free answer body. Citation and footer are added by the formatter."""
        if evidence.mode == "structured":
            body = render_structured(evidence)
        else:
            body = self._from_chunks(question, evidence, validation_error)
        return Candidate(body=body, source_url=evidence.source_url, last_updated=evidence.last_updated)

    def refusal_body(self, prompt_name: str) -> str:
        """Load a URL-free refusal / redirect body from `prompts/`."""
        if prompt_name not in REFUSAL_PROMPTS:
            raise ValueError(f"unknown refusal prompt: {prompt_name}")
        return load_prompt(prompt_name, self._prompts_dir)

    def _from_chunks(self, question: str, evidence: Evidence, validation_error: str | None) -> str:
        if self._llm is not None:
            body = self._ask_llm(question, evidence.chunks, validation_error)
            if body:
                return body
        return extractive_answer(question, evidence.chunks)

    def _ask_llm(
        self,
        question: str,
        chunks: tuple[EvidenceChunk, ...],
        validation_error: str | None,
    ) -> str:
        context = _compact_context(chunks)
        user = f"Context:\n{context}\n\nQ: {question}"
        if validation_error:
            user += f"\n\nRejected ({validation_error}). Retry: ≤3 sentences, no URL, no advice."
        try:
            assert self._llm is not None
            return self._llm.complete(load_prompt("answer_system.txt", self._prompts_dir), user).strip()
        except Exception:  # noqa: BLE001 - a failed call falls back to copying retrieved text
            return ""


def _compact_context(chunks: tuple[EvidenceChunk, ...]) -> str:
    """Trim retrieved text so answer calls stay small under Groq TPM/TPD limits."""
    if not chunks:
        return ""
    summary = next((chunk for chunk in chunks if chunk.fact_type == "scheme_summary"), None)
    selected: list[EvidenceChunk] = (
        [summary] if summary is not None else list(chunks[:_MAX_CONTEXT_CHUNKS])
    )

    parts: list[str] = []
    budget = _MAX_CONTEXT_CHARS
    for chunk in selected:
        text = " ".join(chunk.content.split())
        if len(text) > budget:
            text = text[:budget].rsplit(" ", 1)[0].rstrip(",;:")
        if text:
            parts.append(text)
            budget -= len(text) + 1
        if budget <= 40:
            break
    return "\n".join(parts)


def extractive_answer(question: str, chunks: tuple[EvidenceChunk, ...]) -> str:
    """Copy the best-matching retrieved sentence, plus its continuation. Nothing is invented."""
    if not chunks:
        return ""

    # Descriptive / overview evidence prefers the scheme_summary card.
    summary = next((chunk for chunk in chunks if chunk.fact_type == "scheme_summary"), None)
    if summary is not None:
        return truncate_sentences(summary.content, 3)

    wanted = _keywords(question)
    best: tuple[int, int, list[str]] | None = None
    for chunk in chunks:
        sentences = split_sentences(_RS_DOT.sub("Rs ", chunk.content))
        for index, sentence in enumerate(sentences):
            score = len(wanted & _keywords(sentence))
            if best is None or score > best[0]:
                best = (score, index, sentences)
    if best is None:
        return ""
    _, index, sentences = best
    picked = [sentences[index]]
    if index + 1 < len(sentences) and not _LABEL_START.match(sentences[index + 1]):
        picked.append(sentences[index + 1])
    return truncate_sentences(" ".join(picked), 3)


def _keywords(text: str) -> set[str]:
    return {_stem(word) for word in normalize(text).split() if word not in _STOPWORDS and len(word) > 1}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word
