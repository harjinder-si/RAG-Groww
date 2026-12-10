"""Scheme resolution. An unknown fund is out of corpus, never a nearest-name guess."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from src.common.schemas import SchemeSource

_CAP_JOIN = re.compile(r"\b(mid|small|large|multi|flexi)cap\b")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DROP_WORDS = {"direct", "growth", "plan", "fund"}

# Fund houses that are not in the corpus. HDFC and ICICI are handled separately below.
_OTHER_AMCS: tuple[str, ...] = (
    "sbi",
    "axis",
    "parag parikh",
    "ppfas",
    "kotak",
    "nippon",
    "uti",
    "mirae",
    "dsp",
    "tata",
    "aditya birla",
    "sundaram",
    "franklin",
    "quant",
    "motilal",
    "invesco",
    "edelweiss",
    "bandhan",
    "canara robeco",
    "hsbc",
    "baroda",
)
_SUPPORTED_AMC_WORDS = ("hdfc", "icici")
_FUND_WORDS = (
    "cap",
    "fund",
    "etf",
    "fof",
    "elss",
    "index",
    "nifty",
    "sensex",
    "liquid",
    "bluechip",
    "blue chip",
    "debt",
    "hybrid",
    "balanced",
    "gold",
    "scheme",
)


def normalize(text: str) -> str:
    """Lowercase, split `midcap` into `mid cap`, turn punctuation into spaces."""
    lowered = text.lower().replace("&", " and ")
    lowered = _CAP_JOIN.sub(r"\1 cap", lowered)
    return _NON_ALNUM.sub(" ", lowered).strip()


def contains_phrase(normalized: str, phrase: str) -> bool:
    return f" {phrase} " in f" {normalized} "


@dataclass(frozen=True)
class ResolveResult:
    scheme_ids: tuple[str, ...]
    unlisted_fund: bool

    @property
    def single(self) -> str | None:
        return self.scheme_ids[0] if len(self.scheme_ids) == 1 else None


class SchemeResolver:
    def __init__(self, schemes: Iterable[SchemeSource]) -> None:
        self._aliases: dict[str, tuple[str, ...]] = {}
        self._names: dict[str, str] = {}
        for scheme in schemes:
            self._names[scheme.scheme_id] = scheme.scheme_name
            self._aliases[scheme.scheme_id] = _aliases(scheme)

    def resolve(self, text: str) -> ResolveResult:
        normalized = normalize(text)
        found = [
            scheme_id
            for scheme_id, aliases in self._aliases.items()
            if any(contains_phrase(normalized, alias) for alias in aliases)
        ]
        unlisted = False
        if not found:
            mentions_supported_amc = any(contains_phrase(normalized, w) for w in _SUPPORTED_AMC_WORDS)
            mentions_fund = any(contains_phrase(normalized, word) for word in _FUND_WORDS)
            unlisted = any(contains_phrase(normalized, amc) for amc in _OTHER_AMCS) or (
                mentions_supported_amc and mentions_fund
            )
        return ResolveResult(scheme_ids=tuple(found), unlisted_fund=unlisted)

    def scheme_name(self, scheme_id: str) -> str:
        return self._names[scheme_id]


def _aliases(scheme: SchemeSource) -> tuple[str, ...]:
    full = normalize(scheme.scheme_name)
    core_words = [word for word in full.split() if word not in _DROP_WORDS]
    core = " ".join(core_words)
    aliases = {full, normalize(scheme.scheme_id.replace("-", " ")), core}
    if core_words and core_words[-1] == "fof":
        aliases.add(" ".join(core_words[:-1]))
    for alias in list(aliases):
        if alias.startswith("icici prudential "):
            rest = alias[len("icici prudential ") :]
            aliases.add(f"icici {rest}")
            aliases.add(f"icici pru {rest}")
    return tuple(sorted(aliases, key=len, reverse=True))
