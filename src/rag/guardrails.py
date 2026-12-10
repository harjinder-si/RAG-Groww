"""Input and output guardrails. Pure regex, no network, and the matched text is never returned."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PiiCheckResult:
    """`category` names the kind of identifier. It never carries the matched value."""

    blocked: bool
    category: str | None = None


@dataclass(frozen=True)
class LeakageCheckResult:
    blocked: bool
    phrase: str | None = None


# Public scheme-contact addresses published on Groww pages. They appear in indexed
# content / embed_text and must not be treated as user PII.
_SCHEME_CONTACT_EMAILS: frozenset[str] = frozenset(
    {
        "enq_h@camsonline.com",
        "shareholders.relations@hdfcfund.com",
    }
)

_EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)+", re.IGNORECASE)

# Checked in this order. OTP first, so "OTP 482913" is not reported as an account number.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "otp",
        re.compile(
            r"\b(?:otp|one[\s-]?time[\s-]?(?:password|pin|code))\b[^.\n]{0,30}?(?<![\d.])\d{4,8}(?![\d.])"
            r"|(?<![\d.])\d{4,8}(?![\d.])[^.\n]{0,20}?\b(?:otp|one[\s-]?time[\s-]?(?:password|pin|code))\b",
            re.IGNORECASE,
        ),
    ),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE)),
    ("aadhaar", re.compile(r"(?<![\d.])[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?![\d.])")),
    ("email", _EMAIL_PATTERN),
    ("phone", re.compile(r"(?<![\d.])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\d.])")),
    (
        "account",
        re.compile(
            r"\b(?:account|acct|a/c|folio|demat|dp\s?id|client\s?id)\b"
            r"\s*(?:no\.?|number|num|id|#)?\s*[:\-]?\s*(?=[\w/-]*\d)[\w/-]{6,}",
            re.IGNORECASE,
        ),
    ),
)


def _has_user_email(text: str) -> bool:
    """True only when an email is present that is not a known scheme contact."""
    for match in _EMAIL_PATTERN.finditer(text):
        if match.group(0).lower() not in _SCHEME_CONTACT_EMAILS:
            return True
    return False


def check_pii(text: str) -> PiiCheckResult:
    """Block PAN, Aadhaar, email, Indian mobile, account or folio numbers, and OTP messages."""
    for category, pattern in _PII_PATTERNS:
        if category == "email":
            if _has_user_email(text):
                return PiiCheckResult(blocked=True, category="email")
            continue
        if pattern.search(text):
            return PiiCheckResult(blocked=True, category=category)
    return PiiCheckResult(blocked=False)


# The bare phrase "invest in" is not listed: factual corpus text can mention investing.
_LEAKAGE_PHRASES: tuple[str, ...] = (
    "recommend",
    "you should",
    "better than",
    "best fund",
    "should invest in",
    "invest in the best",
    "higher return",
    "outperform",
    "buy now",
    "good buy",
)
_LEAKAGE_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(phrase).replace(r"\ ", r"\s+") for phrase in _LEAKAGE_PHRASES) + r")",
    re.IGNORECASE,
)


def check_advisory_leakage(text: str) -> LeakageCheckResult:
    """Catch advice-shaped wording in text that is about to be shown to the user."""
    match = _LEAKAGE_PATTERN.search(text)
    if match is None:
        return LeakageCheckResult(blocked=False)
    return LeakageCheckResult(blocked=True, phrase=" ".join(match.group(0).lower().split()))
