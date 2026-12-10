"""Validate a candidate answer and render the display block (task 2.6).

`validate_and_format` checks, in order:
1. Strip trailing `Source:` / `Last updated` lines the model added.
2. Build `Answer` (1–3 sentences, no URL in body).
3. Citation must be one of: evidence Groww URL (factual), or configured policy URL
   (refusal / performance) — and must appear in the caller’s `allowed_urls`.
4. Run `check_advisory_leakage`.
5. On failure: retry once; second failure → safe refusal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable
from urllib.parse import urlparse

from pydantic import ValidationError

from src.common.config import canonical_citation_url, is_citation_allowed
from src.common.constants import (
    AMFI_EDUCATION_URL,
    AMC_NO_FETCH_HOSTS,
    FACTSHEET_URLS,
    last_updated_footer,
)
from src.common.schemas import Answer
from src.rag.guardrails import check_advisory_leakage
from src.rag.models import Candidate

_FACTSHEETS = frozenset(
    canonical for url in FACTSHEET_URLS if (canonical := canonical_citation_url(url))
)

# Trailing citation / footer the model may have appended. The formatter adds its own.
_TRAILER = re.compile(
    r"(?im)^\s*(?:\*\*)?(?:sources?|last updated)\b.*\Z",
    re.DOTALL,
)


class AnswerRejected(ValueError):
    """A candidate failed validation. The message is safe to hand back to the generator."""


@dataclass(frozen=True)
class ValidatedAnswer:
    answer: Answer
    formatted_text: str
    validated: bool
    used_fallback: bool = False


def strip_trailer(body: str) -> str:
    """Step 1: remove trailing Source / Last updated lines the model added."""
    return _TRAILER.sub("", body).strip()


def validate_candidate(candidate: Candidate, allowed_urls: Iterable[str]) -> Answer:
    """Steps 1–4. Raises AnswerRejected on the first failure."""
    # 1. Strip model-added Source / Last updated trailers; collapse whitespace.
    body = " ".join(strip_trailer(candidate.body).split())

    # 2. Build Answer — enforces 1–3 sentences and no URL in the body.
    try:
        answer = Answer(
            body=body,
            source_url=candidate.source_url,
            last_updated=candidate.last_updated,
        )
    except ValidationError as exc:
        raise AnswerRejected(exc.errors()[0]["msg"].removeprefix("Value error, ")) from None

    # 3. Citation must be an allowlisted official URL and in this turn’s allowed set.
    _assert_citation_allowed(str(answer.source_url), allowed_urls)

    # 4. Advisory / recommendation leakage.
    leak = check_advisory_leakage(answer.body)
    if leak.blocked:
        raise AnswerRejected(f"the body contains advisory wording ({leak.phrase})")
    return answer


def _assert_citation_allowed(url: str, allowed_urls: Iterable[str]) -> None:
    """Factual → Groww scheme URL from evidence. Refusal / performance → configured policy URL."""
    cited = canonical_citation_url(url)
    if cited is None or not is_citation_allowed(url):
        raise AnswerRejected("source_url is not an allowed official citation")

    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    # AMC hosts are citable for stored factsheet / portal links only — never a scheme scrape.
    if any(host == amc or host.endswith("." + amc) for amc in AMC_NO_FETCH_HOSTS):
        if cited not in _FACTSHEETS:
            raise AnswerRejected("AMC pages other than the stored factsheet cannot be cited")

    allowed = {
        canonical
        for raw in allowed_urls
        if (canonical := canonical_citation_url(raw)) is not None
    }
    if cited not in allowed:
        raise AnswerRejected("the citation is not in the retrieved evidence")


def format_answer(answer: Answer) -> str:
    """Display block: body, one Source line, last-updated footer."""
    return (
        f"{answer.body}\n\n"
        f"Source: {answer.source_url}\n"
        f"{last_updated_footer(answer.last_updated.isoformat())}"
    )


def validate_and_format(
    candidate: Candidate,
    *,
    allowed_urls: Iterable[str],
    fallback: Candidate,
    retry: Callable[[str], Candidate] | None = None,
) -> ValidatedAnswer:
    """Validate. On failure retry once with the error, then return the safe fallback refusal."""
    urls = list(allowed_urls)
    try:
        answer = validate_candidate(candidate, urls)
        return ValidatedAnswer(answer, format_answer(answer), validated=True)
    except AnswerRejected as first_error:
        error = str(first_error)

    if retry is not None:
        try:
            answer = validate_candidate(retry(error), urls)
            return ValidatedAnswer(answer, format_answer(answer), validated=True)
        except AnswerRejected:
            pass

    # Step 5 (second failure): safe refusal. If the provided fallback is also bad, hard-fail closed.
    try:
        answer = validate_candidate(fallback, [fallback.source_url])
    except AnswerRejected:
        answer = _hard_fallback(fallback.last_updated)
    return ValidatedAnswer(answer, format_answer(answer), validated=False, used_fallback=True)


def _hard_fallback(last_updated: date) -> Answer:
    """Last-resort refusal when even the configured fallback candidate fails validation."""
    return Answer(
        body=(
            "I could not produce a verified answer from my sources for this question. "
            "The link below is the official investor education page."
        ),
        source_url=AMFI_EDUCATION_URL,
        last_updated=last_updated,
    )
