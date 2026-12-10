"""Turn fetched Groww HTML into factual sections under data/processed/.

Sections kept when present: fees, risk, benchmark, tax, objective, managers,
aum_nav, holdings, contacts, how_to (investment minima / process when published),
and lock_in. Scripts, navigation, ads, comparative marketing, and return tables
are stripped. AMFI / SEBI / CAMS pages are never written to data/processed/ —
they are refusal links only, not answer corpus.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from pypdf import PdfReader

from src.common.config import Settings, get_settings, is_fetch_target
from src.common.schemas import SourceRegistry, SourceType
from src.ingestion.fetch import MANIFEST_NAME as FETCH_MANIFEST_NAME
from src.ingestion.fetch import FetchRecord, is_amc_host, load_registry

SectionName = Literal[
    "fees",
    "risk",
    "benchmark",
    "tax",
    "objective",
    "managers",
    "aum_nav",
    "holdings",
    "contacts",
    "how_to",
    "lock_in",
]

SECTION_ORDER: tuple[SectionName, ...] = (
    "fees",
    "risk",
    "benchmark",
    "tax",
    "objective",
    "managers",
    "aum_nav",
    "holdings",
    "contacts",
    "how_to",
    "lock_in",
)

PARSE_MANIFEST_NAME = "parse_manifest.json"
HOLDINGS_SUMMARY_LIMIT = 8

# Heading line → section. Checked in order; first match wins for that line.
_HEADING_RULES: tuple[tuple[re.Pattern[str], SectionName], ...] = (
    (re.compile(r"^exit\s*load\b", re.I), "fees"),
    (re.compile(r"^(total\s+)?expense\s+ratio\b", re.I), "fees"),
    (re.compile(r"^ter\b", re.I), "fees"),
    (re.compile(r"^min(imum)?\s+(sip|investment|lumpsum|installment)\b", re.I), "fees"),
    (re.compile(r"^sip\b", re.I), "fees"),
    (re.compile(r"^scheme\s+riskometer\b", re.I), "risk"),
    (re.compile(r"^riskometer\b", re.I), "risk"),
    (re.compile(r"^benchmark\s+riskometer\b", re.I), "benchmark"),
    (re.compile(r"^benchmark\b", re.I), "benchmark"),
    (re.compile(r"^tax\s+implication\b", re.I), "tax"),
    (re.compile(r"^investment\s+objective\b", re.I), "objective"),
    (re.compile(r"^fund\s+management\b", re.I), "managers"),
    (re.compile(r"^fund\s+size\b|^aum\b|^nav\b", re.I), "aum_nav"),
    (re.compile(r"^holdings?\b", re.I), "holdings"),
    (re.compile(r"^registrar|^rta\b|^phone\b|^e-?mail\b|^address\b", re.I), "contacts"),
    (re.compile(r"^lock[- ]?in(\s+period)?\b", re.I), "lock_in"),
    (re.compile(r"^how\s+to\b", re.I), "how_to"),
    (re.compile(r"minimum\s+investments?", re.I), "how_to"),
)

_SECTION_KEYWORDS: dict[SectionName, tuple[str, ...]] = {
    "fees": (
        "exit load",
        "expense ratio",
        "total expense ratio",
        "ter",
        "stamp duty",
        "minimum sip",
        "min sip",
        "lumpsum",
        "lump sum",
        "minimum investment",
        "minimum installment",
    ),
    "risk": (
        "riskometer",
        "scheme riskometer",
        "principal will be at",
        "very high risk",
        "risk-o-meter",
    ),
    "benchmark": (
        "benchmark riskometer",
        "benchmark",
        "bse 500",
        "nifty 50",
        "nifty 100",
        "nifty midcap",
        "nifty smallcap",
    ),
    "tax": (
        "tax implication",
        "taxed at",
        "ltcg",
        "stcg",
    ),
    "objective": (
        "investment objective",
        "the scheme seeks",
    ),
    "managers": (
        "fund management",
        "fund manager",
        "current fund manager",
    ),
    "aum_nav": (
        "fund size (aum)",
        "fund size",
        "aum",
        "nav",
    ),
    "holdings": (
        "holdings",
        "portfolio",
    ),
    "contacts": (
        "registrar & transfer agent",
        "registrar",
        "rta",
        "camsonline",
    ),
    "how_to": (
        "minimum investments",
        "min. for sip",
        "min. for 1st investment",
        "how to invest",
    ),
    "lock_in": (
        "lock-in",
        "lock in",
        "locked in for",
        "lock in period",
    ),
}

# Lines that must never be indexed as factual content.
_MARKETING_OR_COMPARATIVE = re.compile(
    r"(?i)"
    r"invest now|ask expert|consult our experts|drop your number|mobile number|"
    r"fund simulator|trailing returns|performance table|scheme cagr|benchmark cagr|"
    r"investment could have been|outperform|better than|best fund|which fund|"
    r"sign in|new to mutual funds|call you back|view all|to know more|explore now|"
    r"child'?s education|child'?s wedding|wealth creation planner|"
    r"start siat|take the sebi investor|apply to join|"
    r"authorize .+ contact you|ndnc registration|personal details|"
    r"\bcompare\b|\branking\b|\branks?\b|"
    r"log on to your groww|hassle-free manner on groww|completely paperless"
)

_UI_CHROME = re.compile(
    r"(?i)^("
    r"home|content|selected|monthly|quarterly|weekly|daily|from|to|or|"
    r"investor|distributor|corporate|funds|resources|services|support|"
    r"portfolio|sectors|more details|scheme options|"
    r"fund documents|view quantitative indicators|pause|english|हिन्दी|"
    r"skip to main content|loading\.\.\.|[<>/]|see all|view details|"
    r"name|sector|instruments|assets"
    r")$"
)

# Non-factual page regions that should end the active section carry.
_SECTION_BREAK = re.compile(
    r"(?i)^("
    r"fund performance|fund simulator|investment style box|ideal for|"
    r"more details|scheme options|fund documents|"
    r"systematic transfer plans|sectors|credit rating profile|"
    r"topics of interest|money matters|check past data|compare similar|"
    r"other plans in the same fund|faqs?\b|return calculator|historic returns|"
    r"returns and rankings"
    r")\b"
)

_WHITESPACE = re.compile(r"\s+")


class ParsedSection(BaseModel):
    name: SectionName
    content: str


class ParsedDocument(BaseModel):
    document_id: str
    kind: Literal["scheme", "shared"]
    scheme_id: str | None = None
    scheme_name: str | None = None
    amc: str | None = None
    purpose: str | None = None
    source_url: str
    source_type: SourceType | None = None
    fetched_at: str | None = None
    sections: list[ParsedSection] = Field(default_factory=list)
    gap: str | None = None


def load_fetch_manifest(settings: Settings | None = None) -> list[FetchRecord]:
    active = settings if settings is not None else get_settings()
    path = active.raw_dir / FETCH_MANIFEST_NAME
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [FetchRecord.model_validate(item) for item in payload]


def html_to_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
        tag.decompose()
    lines: list[str] = []
    for raw in soup.get_text("\n").splitlines():
        line = _WHITESPACE.sub(" ", raw).strip()
        if line:
            lines.append(line)
    return lines


def pdf_to_lines(path: Path) -> list[str]:
    reader = PdfReader(str(path))
    chunks: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        for raw in text.splitlines():
            line = _WHITESPACE.sub(" ", raw).strip()
            if line:
                chunks.append(line)
    return chunks


def is_dropped_line(line: str) -> bool:
    if not line or line in {"\u200b", "|"}:
        return True
    if _UI_CHROME.match(line):
        return True
    if _MARKETING_OR_COMPARATIVE.search(line):
        return True
    return False


def clean_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if not is_dropped_line(line)]


def _heading_section(line: str) -> SectionName | None:
    for pattern, section in _HEADING_RULES:
        if pattern.search(line):
            return section
    return None


def _keyword_section(line: str) -> SectionName | None:
    low = line.lower()
    for section in (
        "lock_in",
        "tax",
        "objective",
        "managers",
        "contacts",
        "holdings",
        "aum_nav",
        "how_to",
        "fees",
        "risk",
        "benchmark",
    ):
        for keyword in _SECTION_KEYWORDS[section]:
            if keyword in low:
                if section == "benchmark" and "cagr" in low:
                    continue
                if section == "fees" and keyword == "ter":
                    if not re.search(r"(?i)\bter\b", line):
                        continue
                if section == "aum_nav" and keyword == "nav" and "navigation" in low:
                    continue
                return section
    return None


def sectionize(lines: list[str]) -> dict[SectionName, str]:
    """Split cleaned lines into factual sections (generic heading pass)."""
    cleaned = clean_lines(lines)
    buckets: dict[SectionName, list[str]] = {name: [] for name in SECTION_ORDER}
    current: SectionName | None = None

    for line in cleaned:
        heading = _heading_section(line)
        if heading is not None:
            current = heading
            buckets[current].append(line)
            continue
        if _SECTION_BREAK.match(line):
            current = None
            continue
        if current is not None:
            buckets[current].append(line)
            continue
        hit = _keyword_section(line)
        if hit is not None:
            buckets[hit].append(line)

    captured = {line for values in buckets.values() for line in values}
    for index, line in enumerate(cleaned):
        if line in captured:
            continue
        hit = _keyword_section(line)
        if hit is None:
            continue
        window = cleaned[max(0, index - 1) : index + 3]
        for piece in window:
            if piece not in buckets[hit]:
                buckets[hit].append(piece)

    return {
        name: _WHITESPACE.sub(" ", " ".join(buckets[name])).strip()
        for name in SECTION_ORDER
        if buckets[name]
    }


# --- Groww scheme pages -------------------------------------------------------------

_RATED_RISK = re.compile(r"(?i)\bis rated (?P<risk>[A-Za-z ]+?) risk\b")
_ABOUT_MIN_SIP = re.compile(r"(?i)Minimum SIP Investment is set to (?P<v>₹\s?[\d,]+(?:\.\d+)?)")
_ABOUT_MIN_LUMPSUM = re.compile(r"(?i)Minimum Lumpsum Investment is (?P<v>₹\s?[\d,]+(?:\.\d+)?)")
_ABOUT_EXIT_LOAD = re.compile(r"(?i)(?P<v>Exit load\b.+)$")
_CURRENT_MANAGER = re.compile(
    r"(?P<names>[A-Z][A-Za-z .,'\-]+?)\s+is the Current Fund Manager",
)
_MANAGER_INITIALS = re.compile(r"^[A-Z]{1,4}$")
_PERSON_NAME = re.compile(r"^[A-Z][A-Za-z][A-Za-z .,'\-]{1,60}$")
_PCT = re.compile(r"^-?\d+(?:\.\d+)?%$")
_NO_VALUE = {"--", "-", "—", "n/a", "na"}
_EXIT_BLOCK_END = re.compile(r"(?i)^(stamp duty|tax implication|check past data|compare similar)")
_TAX_BLOCK_END = re.compile(r"(?i)^(check past data|compare similar|fund management)")
_HOLDINGS_END = re.compile(r"(?i)^(see all|minimum investments|understand terms|exit load)")
_PAGE_END_LABELS = (
    "download the app",
    "contact us",
    "other plans in the same fund",
    "faqs",
    "faq",
)


def _norm_label(line: str) -> str:
    return line.strip().rstrip(":").casefold()


def _find_label(lines: list[str], label: str, start: int = 0, end: int | None = None) -> int | None:
    wanted = _norm_label(label)
    stop = len(lines) if end is None else min(end, len(lines))
    for index in range(start, stop):
        if _norm_label(lines[index]) == wanted:
            return index
    return None


def _value_after(lines: list[str], index: int | None) -> str | None:
    if index is None or index + 1 >= len(lines):
        return None
    value = lines[index + 1].strip()
    if not value or value.casefold() in _NO_VALUE:
        return None
    return value


def _labelled_value(lines: list[str], label: str, start: int, end: int) -> str | None:
    """Value for a label that is either `Label: value` on one line or `Label` then `value`.

    Server-sent HTML and the browser-rendered DOM lay the same block out differently.
    """
    wanted = _norm_label(label)
    for index in range(start, min(end, len(lines))):
        line = lines[index].strip()
        if not line.casefold().startswith(wanted):
            continue
        remainder = line[len(label) :].lstrip(" :").strip()
        if remainder and remainder.casefold() not in _NO_VALUE:
            return remainder
        return _value_after(lines, index)
    return None


def _sentence(label: str, value: str) -> str:
    text = f"{label}: {value.strip()}"
    return text if text.endswith((".", "!", "?")) else text + "."


def _main_content(lines: list[str]) -> list[str]:
    """Drop FAQs, other-plan tables, and the Groww site footer."""
    for index, line in enumerate(lines):
        if _norm_label(line) in _PAGE_END_LABELS:
            return lines[:index]
    return lines


def _extract_managers(lines: list[str]) -> str | None:
    names: list[str] = []
    start = _find_label(lines, "Fund management")
    if start is not None:
        stop = len(lines)
        for marker in ("About ", "Investment Objective", "Fund benchmark"):
            for index in range(start + 1, len(lines)):
                if lines[index].startswith(marker) or _norm_label(lines[index]) == _norm_label(marker):
                    stop = min(stop, index)
                    break
        index = start + 1
        while index < stop:
            line = lines[index].strip()
            if _MANAGER_INITIALS.fullmatch(line) and index + 1 < stop:
                candidate = lines[index + 1].strip()
                if _PERSON_NAME.fullmatch(candidate) and "Fund" not in candidate:
                    if candidate not in names:
                        names.append(candidate)
                    index += 2
                    continue
            if line in {"Education", "Experience", "Also manages these schemes", "View details"}:
                index += 1
                continue
            index += 1
    if not names:
        for line in lines:
            match = _CURRENT_MANAGER.search(line)
            if match:
                for part in re.split(r"\s+and\s+|,\s*", match.group("names")):
                    name = part.strip(" .")
                    if name and name not in names:
                        names.append(name)
                break
    if not names:
        return None
    return ", ".join(names)


def _extract_holdings(lines: list[str]) -> str | None:
    start = next(
        (i for i, line in enumerate(lines) if re.match(r"(?i)^holdings?\s*\(", line.strip())),
        None,
    )
    if start is None:
        return None
    cursor = start + 1
    while cursor < len(lines) and _norm_label(lines[cursor]) in {
        "name",
        "sector",
        "instruments",
        "assets",
    }:
        cursor += 1
    pieces: list[str] = []
    while cursor + 3 < len(lines) and len(pieces) < HOLDINGS_SUMMARY_LIMIT:
        if _HOLDINGS_END.match(lines[cursor]):
            break
        name, _sector, _instrument, assets = (
            lines[cursor].strip(),
            lines[cursor + 1].strip(),
            lines[cursor + 2].strip(),
            lines[cursor + 3].strip(),
        )
        if not _PCT.fullmatch(assets):
            cursor += 1
            continue
        if is_dropped_line(name) or _MARKETING_OR_COMPARATIVE.search(name):
            cursor += 4
            continue
        pieces.append(f"{name} {assets}")
        cursor += 4
    if not pieces:
        return None
    return "; ".join(pieces)


def _extract_contacts(lines: list[str]) -> str | None:
    parts: list[str] = []
    rta = _value_after(lines, _find_label(lines, "Registrar & Transfer Agent"))
    if rta:
        parts.append(_sentence("Registrar & Transfer Agent", rta)[:-1])
    # RTA email sits under the RTA block (second Email after the agent name).
    rta_at = _find_label(lines, "Registrar & Transfer Agent")
    if rta_at is not None:
        rta_email = _labelled_value(lines, "Email", rta_at, rta_at + 8)
        if rta_email and "@" in rta_email:
            parts.append(f"RTA email: {rta_email}")

    house_start = _find_label(lines, "Fund house")
    house_end = rta_at if rta_at is not None else len(lines)
    if house_start is not None:
        phone = _labelled_value(lines, "Phone", house_start, house_end)
        email = _labelled_value(lines, "E-mail", house_start, house_end)
        address = _labelled_value(lines, "Address", house_start, house_end)
        contact_bits: list[str] = []
        if phone:
            contact_bits.append(f"Phone {phone}")
        if email and "@" in email:
            contact_bits.append(f"E-mail {email}")
        if address:
            contact_bits.append(address)
        if contact_bits:
            parts.append("AMC contact: " + "; ".join(contact_bits))
    if not parts:
        return None
    return ". ".join(parts) + "."


def parse_groww_lines(lines: list[str]) -> dict[SectionName, str]:
    """Pull the factual sections out of one Groww scheme page.

    A block that is missing from the page is left out. Nothing is filled from
    another source, so the extract step sees the gap as a null field.
    """
    main = _main_content(lines)
    about = next((line for line in main if _RATED_RISK.search(line)), "")

    fees: list[str] = []

    expense: str | None = None
    for index, line in enumerate(main):
        if _norm_label(line) == "expense ratio":
            candidate = _value_after(main, index)
            if candidate and re.match(r"^[\d₹]", candidate):
                # Keep the qualifier printed under the figure, e.g. "Exclusive of GST & statutory charges".
                note = main[index + 2].strip() if index + 2 < len(main) else ""
                if re.match(r"(?i)^exclusive of\b", note):
                    candidate = f"{candidate} ({note})"
                expense = candidate
                break
    if expense:
        fees.append(_sentence("Expense ratio", expense))

    minimums = _find_label(main, "Minimum investments")
    window_end = None if minimums is None else minimums + 12
    first = _value_after(main, _find_label(main, "Min. for 1st investment", minimums or 0, window_end))
    second = _value_after(main, _find_label(main, "Min. for 2nd investment", minimums or 0, window_end))
    sip = _value_after(main, _find_label(main, "Min. for SIP", minimums or 0, window_end))
    if sip is None:
        sip = _value_after(main, _find_label(main, "Min. for SIP"))
    if sip is None and (match := _ABOUT_MIN_SIP.search(about)):
        sip = match.group("v")
    if sip:
        fees.append(_sentence("Min. for SIP", sip))
    if first:
        fees.append(_sentence("Min. for 1st investment", first))
    if second:
        fees.append(_sentence("Min. for 2nd investment", second))
    if match := _ABOUT_MIN_LUMPSUM.search(about):
        fees.append(_sentence("Minimum lumpsum investment", match.group("v")))

    exit_load: list[str] = []
    stamp_duty: str | None = None
    tax: str | None = None
    block = _find_label(main, "Exit load, stamp duty and tax")
    if block is not None:
        cursor = block + 1
        if cursor < len(main) and _norm_label(main[cursor]) == "exit load":
            cursor += 1
        while cursor < len(main) and cursor - block < 8 and not _EXIT_BLOCK_END.match(main[cursor]):
            exit_load.append(main[cursor])
            cursor += 1
        stamp_duty = _labelled_value(main, "Stamp duty on investment", block, block + 14)
        tax_at = _find_label(main, "Tax implication", block, block + 16)
        if tax_at is not None:
            tax_lines: list[str] = []
            cursor = tax_at + 1
            while cursor < len(main) and cursor - tax_at < 4 and not _TAX_BLOCK_END.match(main[cursor]):
                tax_lines.append(main[cursor])
                cursor += 1
            tax = " ".join(tax_lines) or None
    if not exit_load and (match := _ABOUT_EXIT_LOAD.search(about)):
        exit_load = [match.group("v")]
    if exit_load:
        fees.append(_sentence("Exit load", " ".join(exit_load)))
    if stamp_duty:
        fees.append(_sentence("Stamp duty on investment", stamp_duty))

    buckets: dict[SectionName, list[str]] = {name: [] for name in SECTION_ORDER}
    buckets["fees"] = [piece for piece in fees if not is_dropped_line(piece.split(": ", 1)[1])]

    if match := _RATED_RISK.search(about):
        buckets["risk"].append(_sentence("Riskometer", match.group("risk").strip()))

    benchmark_at = _find_label(main, "Fund benchmark")
    benchmark = _value_after(main, benchmark_at)
    if benchmark and not benchmark.casefold().startswith("scheme information document"):
        buckets["benchmark"].append(_sentence("Benchmark", benchmark))

    if tax and not is_dropped_line(tax):
        buckets["tax"].append(_sentence("Tax implication", tax))

    objective = _value_after(main, _find_label(main, "Investment Objective"))
    if objective and not is_dropped_line(objective):
        buckets["objective"].append(_sentence("Investment objective", objective))

    managers = _extract_managers(main)
    if managers:
        buckets["managers"].append(_sentence("Fund managers", managers))

    aum_nav: list[str] = []
    nav_date = None
    for index, line in enumerate(main):
        if re.match(r"(?i)^nav:\s*", line.strip()):
            nav_date = line.split(":", 1)[1].strip()
            nav_value = _value_after(main, index)
            if nav_value and re.match(r"^₹", nav_value):
                as_of = f" (as of {nav_date})" if nav_date else ""
                aum_nav.append(_sentence("NAV", f"{nav_value}{as_of}"))
            break
    aum = _value_after(main, _find_label(main, "Fund size (AUM)"))
    if aum and re.search(r"₹|\d", aum):
        aum_nav.append(_sentence("Fund size (AUM)", aum))
    buckets["aum_nav"] = aum_nav

    holdings = _extract_holdings(main)
    if holdings:
        buckets["holdings"].append(_sentence("Holdings", holdings))

    contacts = _extract_contacts(main)
    if contacts and not is_dropped_line(contacts):
        buckets["contacts"].append(contacts)

    # Investment minima already live under fees; keep how_to only for explicit how-to copy
    # that is not Groww marketing chrome (usually absent on these pages).

    lock_at = next(
        (i for i, line in enumerate(main) if re.fullmatch(r"(?i)lock[- ]?in( period)?:?", line.strip())),
        None,
    )
    lock_value = _value_after(main, lock_at)
    if lock_value:
        buckets["lock_in"].append(_sentence("Lock-in", lock_value))

    return {
        name: _WHITESPACE.sub(" ", " ".join(buckets[name])).strip()
        for name in SECTION_ORDER
        if buckets[name]
    }


def scheme_name_on_page(scheme_name: str, lines: list[str]) -> bool:
    wanted = _WHITESPACE.sub(" ", scheme_name).strip().casefold()
    return any(wanted in line.casefold() for line in lines)


def extract_lines_from_file(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix in {".html", ".htm"}:
        return html_to_lines(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".pdf":
        return pdf_to_lines(path)
    raise ValueError(f"unsupported raw file type: {path.suffix}")


def parse_document(
    *,
    fetch_record: FetchRecord,
    raw_dir: Path,
    registry: SourceRegistry,
) -> ParsedDocument:
    scheme_id: str | None = None
    scheme_name: str | None = None
    amc: str | None = None
    purpose: str | None = None
    source_type: SourceType | None = None

    if fetch_record.kind == "scheme":
        for scheme in registry.schemes:
            if scheme.scheme_id == fetch_record.document_id:
                scheme_id = scheme.scheme_id
                scheme_name = scheme.scheme_name
                amc = scheme.amc
                source_type = scheme.source_type
                break
        else:
            scheme_id = fetch_record.document_id
    else:
        for document in registry.shared_documents:
            if document.document_id == fetch_record.document_id:
                purpose = document.purpose
                source_type = document.source_type
                break

    base = ParsedDocument(
        document_id=fetch_record.document_id,
        kind=fetch_record.kind,
        scheme_id=scheme_id,
        scheme_name=scheme_name,
        amc=amc,
        purpose=purpose,
        source_url=fetch_record.source_url,
        source_type=source_type,
        fetched_at=fetch_record.fetched_at,
    )

    # AMFI / SEBI / CAMS are refusal redirects — never parse them into the answer corpus.
    if fetch_record.kind != "scheme":
        base.gap = "not_answer_corpus"
        return base
    if is_amc_host(fetch_record.source_url) or not is_fetch_target(fetch_record.source_url):
        base.gap = "source_not_a_fetch_target"
        return base
    if fetch_record.gap and not fetch_record.path:
        base.gap = f"fetch_gap:{fetch_record.gap}"
        return base
    if not fetch_record.path:
        base.gap = "missing_raw_path"
        return base

    raw_path = raw_dir / fetch_record.path
    if not raw_path.is_file():
        base.gap = "raw_file_missing"
        return base

    try:
        lines = extract_lines_from_file(raw_path)
    except Exception as exc:  # noqa: BLE001 - keep the batch moving
        base.gap = f"parse_error:{type(exc).__name__}"
        return base

    if scheme_name and not scheme_name_on_page(scheme_name, lines):
        base.gap = "scheme_name_not_on_page"
        return base
    sections = parse_groww_lines(lines)
    if not sections:
        base.gap = "no_factual_sections"
        return base

    base.sections = [
        ParsedSection(name=name, content=content)
        for name, content in sections.items()
        if content
    ]
    return base


def _write_processed(processed_dir: Path, document: ParsedDocument) -> Path | None:
    target = processed_dir / f"{document.document_id}.json"
    if document.gap:
        if target.exists():
            target.unlink()
        return None
    target.write_text(
        json.dumps(document.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def prune_stale_processed(processed_dir: Path, keep_ids: set[str]) -> list[str]:
    """Delete processed JSON for documents that are no longer in the fetch manifest."""
    removed: list[str] = []
    for path in sorted(processed_dir.glob("*.json")):
        if path.name != PARSE_MANIFEST_NAME and path.stem not in keep_ids:
            path.unlink()
            removed.append(path.name)
    return removed


def _write_parse_manifest(processed_dir: Path, documents: list[ParsedDocument]) -> Path:
    path = processed_dir / PARSE_MANIFEST_NAME
    payload = []
    for document in documents:
        payload.append(
            {
                "document_id": document.document_id,
                "kind": document.kind,
                "source_url": document.source_url,
                "section_names": [section.name for section in document.sections],
                "path": None if document.gap else f"{document.document_id}.json",
                "gap": document.gap,
            }
        )
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def parse_corpus(
    *,
    settings: Settings | None = None,
    registry: SourceRegistry | None = None,
    fetch_records: list[FetchRecord] | None = None,
) -> list[ParsedDocument]:
    active = settings if settings is not None else get_settings()
    source = registry if registry is not None else load_registry(active)
    records = fetch_records if fetch_records is not None else load_fetch_manifest(active)
    # Only scheme snapshots belong in data/processed/.
    scheme_records = [record for record in records if record.kind == "scheme"]
    active.processed_dir.mkdir(parents=True, exist_ok=True)
    prune_stale_processed(active.processed_dir, {record.document_id for record in scheme_records})

    documents: list[ParsedDocument] = []
    for record in records:
        document = parse_document(
            fetch_record=record,
            raw_dir=active.raw_dir,
            registry=source,
        )
        _write_processed(active.processed_dir, document)
        documents.append(document)

    # Manifest lists only schemes so AMFI/SEBI never appear as answer-corpus rows.
    _write_parse_manifest(active.processed_dir, [doc for doc in documents if doc.kind == "scheme"])
    return documents


def main() -> None:
    documents = parse_corpus()
    schemes = [document for document in documents if document.kind == "scheme"]
    saved = sum(1 for document in schemes if document.sections and not document.gap)
    gaps = sum(1 for document in schemes if document.gap)
    print(f"Parsed {len(schemes)} Groww schemes: {saved} saved, {gaps} gaps.")
    print(f"Manifest: {get_settings().processed_dir / PARSE_MANIFEST_NAME}")


if __name__ == "__main__":
    main()
