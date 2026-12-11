"""Build embeddable chunks from data/processed/*.json (task 1.5).

Strategy (see docs/implementation-plan.md §1.5):

* Input is Groww scheme processed JSON only. No AMFI/SEBI/ELSS answer chunks.
* The unit is the labeled fact, not the section. Multi-label sections (fees, aum_nav,
  contacts) split into atoms via labels.py.
* Each scheme gets one chunk per published fact type plus one scheme_summary.
* embed_text always starts with the scheme name — many schemes share identical strings
  (riskometer, stamp duty, min SIP, RTA). content stays verbatim for citation.
* No chunk may exceed chunk_soft_max_tokens words of embed_text. Going over fails the job.

Writes data/structured/chunks.json and data/structured/chunk_manifest.json.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from src.common.config import Settings, get_settings
from src.common.schemas import ChunkRecord, FactType
from src.ingestion import labels
from src.ingestion.documents import ParsedDocument

CHUNKS_NAME = "chunks.json"
CHUNK_MANIFEST_NAME = "chunk_manifest.json"

# fact_type, source label(s), retrieval alias (query-facing, not new facts).
# min_lumpsum prefers Minimum lumpsum investment, else Min. for 1st investment.
# rta keeps Registrar + RTA email together.
SCHEME_FACT_SPECS: tuple[tuple[FactType, tuple[str, ...], str], ...] = (
    ("expense_ratio", (labels.EXPENSE_RATIO,), "expense ratio / TER"),
    ("min_sip", (labels.MIN_SIP,), "minimum SIP"),
    ("min_lumpsum", (labels.MIN_LUMPSUM, labels.MIN_FIRST), "minimum lumpsum investment"),
    ("min_lumpsum_additional", (labels.MIN_SECOND,), "minimum additional lumpsum"),
    ("exit_load", (labels.EXIT_LOAD,), "exit load"),
    ("stamp_duty", (labels.STAMP_DUTY,), "stamp duty"),
    ("riskometer", (labels.RISKOMETER,), "riskometer / risk level"),
    ("benchmark", (labels.BENCHMARK,), "benchmark index"),
    ("tax_implication", (labels.TAX_IMPLICATION,), "tax on redemption"),
    ("investment_objective", (labels.INVESTMENT_OBJECTIVE,), "investment objective"),
    ("fund_managers", (labels.FUND_MANAGERS,), "fund managers"),
    ("nav", (labels.NAV,), "NAV"),
    ("aum", (labels.AUM,), "fund size / AUM"),
    ("holdings", (labels.HOLDINGS,), "holdings / portfolio / top stocks"),
    ("rta", (labels.RTA, labels.RTA_EMAIL), "RTA / registrar"),
    ("amc_contact", (labels.AMC_CONTACT,), "AMC contact"),
)

SCHEME_CHUNK_TYPES: tuple[FactType, ...] = tuple(spec[0] for spec in SCHEME_FACT_SPECS) + (
    "scheme_summary",
)

_CALL_TO_ACTION = re.compile(r"(?i)\bclick here\b[^.]*\.?")
_EXIT_LOAD_LEAD = re.compile(r"(?i)^exit load of\s+")


def approx_tokens(text: str) -> int:
    """Whitespace word count. The embedding window is checked against words."""
    return len(text.split()) if text.strip() else 0


def normalize_space(text: str) -> str:
    return labels.normalize_space(text)


def strip_calls_to_action(text: str) -> str:
    return normalize_space(_CALL_TO_ACTION.sub(" ", text))


def load_processed_documents(processed_dir: Path) -> list[ParsedDocument]:
    documents: list[ParsedDocument] = []
    for path in sorted(processed_dir.glob("*.json")):
        if path.name in {"parse_manifest.json", ".gitkeep"}:
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        documents.append(ParsedDocument.model_validate(payload))
    return documents


def _last_updated(document: ParsedDocument) -> date:
    if document.fetched_at:
        try:
            return datetime.fromisoformat(document.fetched_at.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    return date.today()


# A planned chunk before it gets an id: (fact_type, section, content, embed prefix).
_Unit = tuple[FactType, str, str, str]


def _scheme_label_index(document: ParsedDocument) -> dict[str, tuple[str, str]]:
    """label -> (value, section name), first occurrence wins."""
    found: dict[str, tuple[str, str]] = {}
    for section in document.sections:
        for label, value in labels.split_labeled(strip_calls_to_action(section.content)).items():
            found.setdefault(label, (value, section.name))
    return found


def _fact_content(
    fact_type: FactType,
    label_names: tuple[str, ...],
    index: dict[str, tuple[str, str]],
) -> tuple[str, str] | None:
    """Verbatim labeled content and source section, or None when Groww printed none.

    For min_lumpsum, only the first matching label is used (Minimum lumpsum, else 1st).
    For rta, Registrar and RTA email are joined when both exist.
    """
    if fact_type == "min_lumpsum":
        for label in label_names:
            if label not in index:
                continue
            value, section = index[label]
            return f"{label}: {value}", section
        return None

    pieces: list[str] = []
    section = ""
    for label in label_names:
        if label not in index:
            continue
        value, section_name = index[label]
        section = section or section_name
        pieces.append(f"{label}: {value}")
    if not pieces:
        return None
    return " ".join(pieces), section


def _summary_text(document: ParsedDocument, index: dict[str, tuple[str, str]]) -> str | None:
    def value(label: str) -> str | None:
        item = index.get(label)
        return labels.strip_final_period(item[0]) if item else None

    exit_load = value(labels.EXIT_LOAD)
    if exit_load:
        exit_load = _EXIT_LOAD_LEAD.sub("", exit_load)
    parts = [
        ("expense ratio", value(labels.EXPENSE_RATIO)),
        ("exit load", exit_load),
        ("minimum SIP", value(labels.MIN_SIP)),
        ("minimum lumpsum", value(labels.MIN_LUMPSUM) or value(labels.MIN_FIRST)),
        ("riskometer", value(labels.RISKOMETER)),
        ("benchmark", value(labels.BENCHMARK)),
    ]
    objective = value(labels.INVESTMENT_OBJECTIVE)
    present = [f"{name} {text}" for name, text in parts if text]
    if objective:
        present.append(f"objective {objective}")
    if not present:
        return None
    return f"{document.scheme_name} ({document.amc}): " + "; ".join(present) + "."


def scheme_units(document: ParsedDocument) -> list[_Unit]:
    index = _scheme_label_index(document)
    prefix = f"{document.scheme_name} ({document.amc})"
    units: list[_Unit] = []
    for fact_type, label_names, alias in SCHEME_FACT_SPECS:
        built = _fact_content(fact_type, label_names, index)
        if built is None:
            continue
        content, section = built
        units.append((fact_type, section, content, f"{prefix} | {alias}"))
    summary = _summary_text(document, index)
    if summary:
        units.append(("scheme_summary", "summary", summary, f"{prefix} | scheme summary"))
    return units


def document_units(document: ParsedDocument) -> list[_Unit]:
    """Only scheme documents produce chunks. Shared / process docs are not answer corpus."""
    if document.kind == "scheme":
        return scheme_units(document)
    return []


def _stable_id(document_id: str, fact_type: str, ordinal: int) -> str:
    base = f"{document_id}__{fact_type}"
    return base if ordinal <= 1 else f"{base}__{ordinal}"


def chunk_document(document: ParsedDocument, *, settings: Settings) -> list[ChunkRecord]:
    if document.gap or not document.sections or not document.source_url:
        return []
    if document.kind != "scheme":
        return []

    last_updated = _last_updated(document)
    counters: dict[str, int] = {}
    chunks: list[ChunkRecord] = []
    for fact_type, section, content, prefix in document_units(document):
        content = normalize_space(content)
        embed_text = f"{prefix}: {content}"
        words = approx_tokens(embed_text)
        if words > settings.chunk_soft_max_tokens:
            raise ValueError(
                f"{document.document_id} {fact_type}: embed_text is {words} words, "
                f"over the {settings.chunk_soft_max_tokens}-word limit"
            )
        counters[fact_type] = counters.get(fact_type, 0) + 1
        chunks.append(
            ChunkRecord(
                chunk_id=_stable_id(document.document_id, fact_type, counters[fact_type]),
                document_id=document.document_id,
                scheme_id=document.scheme_id,
                scheme_name=document.scheme_name,
                amc=document.amc,
                section=section,
                fact_type=fact_type,
                source_url=document.source_url,
                source_type=document.source_type,
                kind="scheme",
                purpose=None,
                last_updated=last_updated,
                content=content,
                embed_text=embed_text,
            )
        )
    return chunks


def write_chunks(structured_dir: Path, chunks: list[ChunkRecord]) -> Path:
    structured_dir.mkdir(parents=True, exist_ok=True)
    path = structured_dir / CHUNKS_NAME
    payload = [chunk.model_dump(mode="json") for chunk in chunks]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_chunk_manifest(structured_dir: Path, chunks: list[ChunkRecord]) -> Path:
    structured_dir.mkdir(parents=True, exist_ok=True)
    by_doc: dict[str, dict[str, object]] = {}
    for chunk in chunks:
        row = by_doc.setdefault(
            chunk.document_id,
            {
                "document_id": chunk.document_id,
                "kind": chunk.kind,
                "source_url": str(chunk.source_url),
                "chunk_count": 0,
                "max_embed_words": 0,
                "fact_types": [],
                "missing_fact_types": [],
            },
        )
        row["chunk_count"] = int(row["chunk_count"]) + 1
        row["max_embed_words"] = max(int(row["max_embed_words"]), approx_tokens(chunk.embed_text))
        types = list(row["fact_types"])
        if chunk.fact_type not in types:
            types.append(chunk.fact_type)
        row["fact_types"] = types
    for row in by_doc.values():
        if row["kind"] == "scheme":
            row["missing_fact_types"] = [
                name for name in SCHEME_CHUNK_TYPES if name not in row["fact_types"]
            ]
    path = structured_dir / CHUNK_MANIFEST_NAME
    path.write_text(json.dumps(list(by_doc.values()), indent=2) + "\n", encoding="utf-8")
    return path


def chunk_corpus(
    *,
    settings: Settings | None = None,
    documents: list[ParsedDocument] | None = None,
) -> list[ChunkRecord]:
    active = settings if settings is not None else get_settings()
    docs = documents if documents is not None else load_processed_documents(active.processed_dir)
    chunks: list[ChunkRecord] = []
    for document in docs:
        chunks.extend(chunk_document(document, settings=active))
    chunks.sort(key=lambda item: item.chunk_id)
    write_chunks(active.structured_dir, chunks)
    write_chunk_manifest(active.structured_dir, chunks)
    return chunks


def main() -> None:
    chunks = chunk_corpus()
    settings = get_settings()
    print(f"Wrote {len(chunks)} chunks to {settings.structured_dir / CHUNKS_NAME}")
    print(f"Manifest: {settings.structured_dir / CHUNK_MANIFEST_NAME}")
    by_type: dict[str, int] = {}
    for chunk in chunks:
        by_type[chunk.fact_type] = by_type.get(chunk.fact_type, 0) + 1
    print("By fact_type: " + ", ".join(f"{name}={count}" for name, count in sorted(by_type.items())))


if __name__ == "__main__":
    main()
