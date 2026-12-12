"""Extract typed scheme facts from the parsed Groww pages into data/structured/scheme_facts.json.

Every value is copied from the Groww snapshot (`Label: value` text in the processed sections).
A field Groww does not publish stays null and is listed in `missing_fields`. Nothing is read
from an AMC page and nothing is guessed. `last_updated` is the snapshot date.

Task 1.4 — see docs/implementation-plan.md §1.4 and architecture §6.4.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from src.common.config import Settings, get_settings
from src.common.schemas import SchemeFacts, SchemeRecord, SourceRegistry
from src.ingestion import labels
from src.ingestion.chunk import load_processed_documents
from src.ingestion.documents import ParsedDocument

FACTS_NAME = "scheme_facts.json"
FACT_FIELDS: tuple[str, ...] = tuple(SchemeFacts.model_fields)

_RISK_LEVELS = {
    "very high": "Very High",
    "moderately high": "Moderately High",
    "moderately low": "Moderately Low",
    "low to moderate": "Low to Moderate",
    "moderate": "Moderate",
    "high": "High",
    "low": "Low",
}
_LOCK_IN = re.compile(r"(?i)lock[- ]?in(?: period)?\s*:?\s*(.+)")
_EXIT_LOAD_LEAD = re.compile(r"(?i)^exit load of\s+")


def labeled_values(document: ParsedDocument) -> dict[str, str]:
    """All `Label: value` pairs across the scheme's sections."""
    values: dict[str, str] = {}
    for section in document.sections:
        for label, value in labels.split_labeled(section.content).items():
            values.setdefault(label, value)
    return values


def _plain(values: dict[str, str], label: str) -> str | None:
    value = values.get(label)
    return labels.strip_final_period(value) if value else None


_EXPENSE_WITH_GST = re.compile(
    r"(?i)Expense ratio:\s*(\d+(?:\.\d+)?%\s*\([^)]*Exclusive of[^)]*\))"
)


def extract_expense_ratio(
    values: dict[str, str],
    document: ParsedDocument | None = None,
) -> str | None:
    """Prefer GST-qualified expense text when the page published it.

    Never keep a bare early SSR % when a hydrated ``Exclusive of GST`` form is
    available in the fees section.
    """
    value = _plain(values, labels.EXPENSE_RATIO)
    if value and re.search(r"(?i)exclusive of", value):
        return value
    if document is not None:
        for section in document.sections:
            if section.name != "fees":
                continue
            match = _EXPENSE_WITH_GST.search(section.content)
            if match:
                return labels.strip_final_period(match.group(1).strip()) or None
    return value


def extract_exit_load(values: dict[str, str]) -> str | None:
    """Groww prints `Exit load: Exit load of 1% ...`. Keep the rule, drop the repeated lead-in."""
    value = _plain(values, labels.EXIT_LOAD)
    if not value:
        return None
    return _EXIT_LOAD_LEAD.sub("", value) or None


def extract_stamp_duty(values: dict[str, str]) -> str | None:
    return _plain(values, labels.STAMP_DUTY)


def extract_tax_implication(values: dict[str, str]) -> str | None:
    return _plain(values, labels.TAX_IMPLICATION)


def extract_min_sip(values: dict[str, str]) -> str | None:
    return _plain(values, labels.MIN_SIP)


def extract_min_lumpsum(values: dict[str, str]) -> str | None:
    return _plain(values, labels.MIN_LUMPSUM) or _plain(values, labels.MIN_FIRST)


def extract_min_lumpsum_additional(values: dict[str, str]) -> str | None:
    return _plain(values, labels.MIN_SECOND)


def extract_riskometer(values: dict[str, str]) -> str | None:
    value = _plain(values, labels.RISKOMETER)
    if not value:
        return None
    return _RISK_LEVELS.get(value.lower())


def extract_benchmark(values: dict[str, str]) -> str | None:
    return _plain(values, labels.BENCHMARK)


def extract_investment_objective(values: dict[str, str]) -> str | None:
    return _plain(values, labels.INVESTMENT_OBJECTIVE)


def extract_fund_managers(values: dict[str, str]) -> str | None:
    return _plain(values, labels.FUND_MANAGERS)


def extract_nav(values: dict[str, str]) -> str | None:
    return _plain(values, labels.NAV)


def extract_aum(values: dict[str, str]) -> str | None:
    return _plain(values, labels.AUM)


def extract_rta(values: dict[str, str]) -> str | None:
    """Registrar + RTA email in one structured field (same pairing as the rta chunk)."""
    registrar = _plain(values, labels.RTA)
    email = _plain(values, labels.RTA_EMAIL)
    if registrar and email:
        return f"{registrar}; {email}"
    return registrar or email


def extract_amc_contact(values: dict[str, str]) -> str | None:
    return _plain(values, labels.AMC_CONTACT)


def extract_lock_in(document: ParsedDocument) -> str | None:
    """Groww scheme pages have no lock-in section today, so this stays null unless one appears."""
    for section in document.sections:
        if section.name != "lock_in":
            continue
        match = _LOCK_IN.search(labels.normalize_space(section.content))
        if match:
            return labels.strip_final_period(match.group(1).strip()) or None
    return None


def fetched_date(document: ParsedDocument) -> date:
    if document.fetched_at:
        try:
            return datetime.fromisoformat(document.fetched_at.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    return date.today()


def extract_scheme_facts(document: ParsedDocument) -> tuple[SchemeFacts, list[str]]:
    values = labeled_values(document)
    facts = SchemeFacts(
        expense_ratio=extract_expense_ratio(values, document),
        exit_load=extract_exit_load(values),
        stamp_duty=extract_stamp_duty(values),
        tax_implication=extract_tax_implication(values),
        min_sip=extract_min_sip(values),
        min_lumpsum=extract_min_lumpsum(values),
        min_lumpsum_additional=extract_min_lumpsum_additional(values),
        riskometer=extract_riskometer(values),
        benchmark=extract_benchmark(values),
        investment_objective=extract_investment_objective(values),
        fund_managers=extract_fund_managers(values),
        aum=extract_aum(values),
        nav=extract_nav(values),
        rta=extract_rta(values),
        amc_contact=extract_amc_contact(values),
        lock_in=extract_lock_in(document),
    )
    missing = [name for name in FACT_FIELDS if getattr(facts, name) is None]
    return facts, missing


def build_scheme_rows(
    documents: list[ParsedDocument],
    registry: SourceRegistry,
) -> list[dict[str, object]]:
    """One row per in-scope scheme that has a parsed document, in registry order."""
    by_id = {document.document_id: document for document in documents if document.kind == "scheme"}
    rows: list[dict[str, object]] = []
    for scheme in registry.schemes:
        document = by_id.get(scheme.scheme_id)
        if document is None or document.gap or not document.sections or not scheme.allowed:
            continue
        facts, missing = extract_scheme_facts(document)
        record = SchemeRecord(
            scheme_id=scheme.scheme_id,
            scheme_name=scheme.scheme_name,
            amc=scheme.amc,
            category=scheme.category,
            source_url=document.source_url,
            facts=facts,
            last_updated=fetched_date(document),
            fetched_at=document.fetched_at,
        )
        row = record.model_dump(mode="json")
        row["missing_fields"] = missing
        rows.append(row)
    return rows


def write_scheme_facts(structured_dir: Path, rows: list[dict[str, object]]) -> Path:
    structured_dir.mkdir(parents=True, exist_ok=True)
    path = structured_dir / FACTS_NAME
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def extract_corpus(
    *,
    settings: Settings | None = None,
    registry: SourceRegistry | None = None,
    documents: list[ParsedDocument] | None = None,
) -> list[dict[str, object]]:
    active = settings if settings is not None else get_settings()
    if registry is None:
        from src.ingestion.fetch import load_registry

        source = load_registry(active)
    else:
        source = registry
    docs = documents if documents is not None else load_processed_documents(active.processed_dir)
    rows = build_scheme_rows(docs, source)
    write_scheme_facts(active.structured_dir, rows)
    return rows


def main() -> None:
    settings = get_settings()
    rows = extract_corpus(settings=settings)
    print(f"Wrote {len(rows)} schemes to {settings.structured_dir / FACTS_NAME}")
    for row in rows:
        missing = row["missing_fields"]
        note = f" missing={missing}" if missing else ""
        print(f"  {row['scheme_id']}: last_updated={row['last_updated']}{note}")


if __name__ == "__main__":
    main()
