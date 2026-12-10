"""Map question wording onto the fact fields the corpus can answer."""

from __future__ import annotations

import re

from src.rag.resolver import normalize

# Closed map aligned to committed scheme_facts + holdings chunk-only.
STRUCTURED_FIELDS: tuple[str, ...] = (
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
)
CHUNK_ONLY_FIELDS: tuple[str, ...] = ("holdings",)

FIELD_LABELS: dict[str, str] = {
    "expense_ratio": "expense ratio",
    "exit_load": "exit load",
    "stamp_duty": "stamp duty",
    "tax_implication": "tax implication",
    "min_sip": "minimum SIP",
    "min_lumpsum": "minimum lumpsum investment",
    "min_lumpsum_additional": "minimum additional lumpsum",
    "riskometer": "riskometer classification",
    "benchmark": "benchmark",
    "investment_objective": "investment objective",
    "fund_managers": "fund managers",
    "aum": "fund size (AUM)",
    "nav": "NAV",
    "rta": "registrar and transfer agent",
    "amc_contact": "AMC contact",
    "lock_in": "lock-in period",
    "holdings": "holdings",
}

_SIMPLE: dict[str, re.Pattern[str]] = {
    "stamp_duty": re.compile(r"\bstamp duty\b"),
    "tax_implication": re.compile(r"\btax(?:ed|es|ation)?\b|\bltcg\b|\bstcg\b"),
    "lock_in": re.compile(r"\block ?in\b"),
    "expense_ratio": re.compile(r"\bexpense\b|\bter\b"),
    "exit_load": re.compile(r"\bexit (?:load|fee)\b|\bredemption charges?\b"),
    "riskometer": re.compile(r"\brisk(?:o ?meter)?\b|\brisky\b"),
    "benchmark": re.compile(r"\bbenchmark\b|\btracks?\b"),
    "investment_objective": re.compile(r"\b(?:investment )?objective\b|\bmandate\b"),
    "fund_managers": re.compile(r"\bfund managers?\b|\bmanagers?\b"),
    "aum": re.compile(r"\baum\b|\bfund size\b|\bassets under management\b"),
    "nav": re.compile(r"\bnav\b|\bnet asset value\b"),
    "rta": re.compile(r"\brta\b|\bregistrar\b|\bcams\b|\btransfer agent\b"),
    "amc_contact": re.compile(
        r"\bamc contact\b"
        r"|\b(?:amc|fund house) (?:phone|email|address|contact)\b"
        r"|\bcontact (?:details?|info|information|number)\b"
    ),
    # Keep holdings on the exact-chunk path. Cosine can rank benchmark above holdings.
    "holdings": re.compile(
        r"\bholdings?\b"
        r"|\bportfolio(?:\s+breakdown)?\b"
        r"|\bmajor\s+holdings?\b"
        r"|\btop\s+(?:10|ten|stocks?|companies|holdings?)\b"
        r"|\bequity\s+allocation\b"
        r"|\bconstituents?\b"
        r"|\bpositions?\b"
        r"|\bstocks?\b"
        r"|\bcompanies\b"
        r"|\bwhat\s+(?:does|do)\b.{0,80}?\b(?:own|hold|invest\s+in)\b"
    ),
    "min_lumpsum_additional": re.compile(
        r"\b(?:2nd|second) investment\b|\badditional (?:lump ?sum|investment)\b|\bmin(?:imum)? for 2nd\b"
    ),
}
_SIP = re.compile(r"\bsip\b")
_LUMPSUM_STRONG = re.compile(r"\blump ?sum\b|\bone time\b|\b1st investment\b|\bfirst investment\b")
_LUMPSUM_WEAK = re.compile(r"\bmin(?:imum)? (?:investment|amount)\b")


def resolve_fields(question: str) -> list[str]:
    """Every field the question mentions, in a stable order."""
    text = normalize(question)
    found = [field for field, pattern in _SIMPLE.items() if pattern.search(text)]
    has_sip = bool(_SIP.search(text))
    has_additional = "min_lumpsum_additional" in found
    if has_sip:
        found.append("min_sip")
    # Prefer the explicit 2nd-investment field over the generic lumpsum alias.
    if not has_additional and (
        _LUMPSUM_STRONG.search(text) or (not has_sip and _LUMPSUM_WEAK.search(text))
    ):
        found.append("min_lumpsum")
    # Preserve first-seen order while dropping duplicates.
    deduped: list[str] = []
    for field in found:
        if field not in deduped:
            deduped.append(field)
    return deduped


def resolve_field(question: str) -> str | None:
    """The one field asked about.

    Multiple fields normally become descriptive (None). Holdings is the exception: it must stay
    on the exact-chunk path, because same-scheme cosine can rank benchmark above holdings.
    """
    found = resolve_fields(question)
    if len(found) == 1:
        return found[0]
    if "holdings" in found:
        return "holdings"
    return None
