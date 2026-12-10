"""Label table for the Groww scheme sections.

Groww prints each fact as `Label: value.` Extraction and chunking share this table so a
Groww label change fails both in the same way. No other module may hard-code the labels.
"""

from __future__ import annotations

import re

# Canonical label -> the text Groww prints before the colon.
EXPENSE_RATIO = "Expense ratio"
MIN_SIP = "Min. for SIP"
MIN_FIRST = "Min. for 1st investment"
MIN_SECOND = "Min. for 2nd investment"
MIN_LUMPSUM = "Minimum lumpsum investment"
EXIT_LOAD = "Exit load"
STAMP_DUTY = "Stamp duty on investment"
RISKOMETER = "Riskometer"
BENCHMARK = "Benchmark"
TAX_IMPLICATION = "Tax implication"
INVESTMENT_OBJECTIVE = "Investment objective"
FUND_MANAGERS = "Fund managers"
NAV = "NAV"
AUM = "Fund size (AUM)"
HOLDINGS = "Holdings"
RTA = "Registrar & Transfer Agent"
RTA_EMAIL = "RTA email"
AMC_CONTACT = "AMC contact"

LABELS: tuple[str, ...] = (
    EXPENSE_RATIO,
    MIN_SIP,
    MIN_FIRST,
    MIN_SECOND,
    MIN_LUMPSUM,
    EXIT_LOAD,
    STAMP_DUTY,
    RISKOMETER,
    BENCHMARK,
    TAX_IMPLICATION,
    INVESTMENT_OBJECTIVE,
    FUND_MANAGERS,
    NAV,
    AUM,
    HOLDINGS,
    RTA,
    RTA_EMAIL,
    AMC_CONTACT,
)

_LABEL_PATTERN = re.compile(
    r"(?<![\w])(" + "|".join(re.escape(label) for label in LABELS) + r"):\s*",
)
_WHITESPACE = re.compile(r"\s+")


def normalize_space(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def split_labeled(text: str) -> dict[str, str]:
    """Return `{label: value}` for every known label in `text`.

    A value runs to the next known label. Periods inside a value (`Rs 1.25 lakh`) are
    never treated as boundaries. The first occurrence of a label wins.
    """
    cleaned = normalize_space(text)
    matches = list(_LABEL_PATTERN.finditer(cleaned))
    found: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(cleaned)
        value = normalize_space(cleaned[match.end() : end])
        if value and match.group(1) not in found:
            found[match.group(1)] = value
    return found


def strip_final_period(value: str) -> str:
    return value[:-1].rstrip() if value.endswith(".") else value
