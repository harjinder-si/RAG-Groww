"""Confirm every Groww scheme URL has official extracted data, and none of it came from Groww.

Groww names the 10 in-scope schemes. Facts are fetched from the official AMC page
stored as source_url. This script checks that chain and fails if any artifact
was fetched or cited from groww.in.

Run from the repo root:

    python scripts/verify_groww_coverage.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.config import get_settings
from src.ingestion.schemes import _SCHEME_ROWS

FACT_FIELDS = (
    "expense_ratio",
    "exit_load",
    "min_sip",
    "min_lumpsum",
    "riskometer",
    "benchmark",
    "lock_in",
)


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _index_by(rows: list[dict], key: str) -> dict[str, dict]:
    return {row[key]: row for row in rows}


def main() -> int:
    settings = get_settings()
    registry = _load(settings.structured_dir / "source_registry.json")
    facts = _index_by(_load(settings.structured_dir / "scheme_facts.json"), "scheme_id")
    fetch_rows = _index_by(_load(settings.raw_dir / "fetch_manifest.json"), "document_id")
    parse_rows = _index_by(_load(settings.processed_dir / "parse_manifest.json"), "document_id")
    chunks = _load(settings.structured_dir / "chunks.json")

    schemes = registry["schemes"]
    registry_by_id = {row["scheme_id"]: row for row in schemes}
    code_by_id = {row["scheme_id"]: row for row in _SCHEME_ROWS}

    failures: list[str] = []
    if len(schemes) != 10 or len(code_by_id) != 10:
        failures.append(f"expected 10 schemes, registry={len(schemes)} code={len(code_by_id)}")

    groww_cited: list[str] = []
    for label, url in _collect_source_urls(fetch_rows, parse_rows, facts, chunks):
        if _host(url) == "groww.in" or "groww.in" in url.lower():
            groww_cited.append(f"{label}: {url}")
    if groww_cited:
        failures.append("groww.in used as a fetched or cited source:\n  " + "\n  ".join(groww_cited))

    print(f"Groww scheme URLs: {len(code_by_id)}")
    print("Each row is one Groww identity. Extracted facts come from the official source, not from Groww.\n")
    header = f"{'scheme':<48} {'fetch':<6} {'parse':<6} {'facts':<6} {'chunks':<7} extracted"
    print(header)
    print("-" * len(header))

    for scheme_id in code_by_id:
        code = code_by_id[scheme_id]
        registered = registry_by_id.get(scheme_id)
        fetched = fetch_rows.get(scheme_id)
        parsed = parse_rows.get(scheme_id)
        fact = facts.get(scheme_id)
        scheme_chunks = [chunk for chunk in chunks if chunk.get("scheme_id") == scheme_id]

        if registered is None:
            failures.append(f"{scheme_id}: missing from source_registry.json")
        elif registered["reference_url"] != code["reference_url"]:
            failures.append(f"{scheme_id}: registry Groww URL does not match schemes.py")
        elif _host(registered["reference_url"]) != "groww.in":
            failures.append(f"{scheme_id}: reference_url is not a groww.in URL")
        elif registered["source_url"] != code["source_url"]:
            failures.append(f"{scheme_id}: official source_url does not match schemes.py")
        elif _host(registered["source_url"]) == "groww.in":
            failures.append(f"{scheme_id}: source_url points at Groww")

        if fetched is None or fetched.get("status_code") != 200:
            failures.append(f"{scheme_id}: no successful fetch")
        elif fetched.get("source_url") != code["source_url"]:
            failures.append(f"{scheme_id}: fetch source_url is not the official page")
        elif not (settings.raw_dir / fetched["path"]).is_file():
            failures.append(f"{scheme_id}: raw snapshot missing")

        if parsed is None:
            failures.append(f"{scheme_id}: no parse manifest row")
        elif not (settings.processed_dir / parsed["path"]).is_file():
            failures.append(f"{scheme_id}: processed file missing")

        present: list[str] = []
        if fact is None:
            failures.append(f"{scheme_id}: no scheme_facts row")
        else:
            if fact.get("source_url") != code["source_url"]:
                failures.append(f"{scheme_id}: facts source_url is not the official page")
            values = fact.get("facts") or {}
            for field in FACT_FIELDS:
                value = values.get(field)
                if value not in (None, "", "NA"):
                    present.append(f"{field}={value if len(str(value)) < 24 else str(value)[:21] + '...'}")
            missing = fact.get("missing_fields") or []
            if missing:
                present.append("missing=" + ",".join(missing))

        if not scheme_chunks:
            failures.append(f"{scheme_id}: no chunks")
        for chunk in scheme_chunks:
            if chunk.get("source_url") != code["source_url"]:
                failures.append(f"{chunk.get('chunk_id')}: chunk source_url is not the official page")

        print(
            f"{scheme_id:<48} "
            f"{'yes' if fetched else 'NO':<6} "
            f"{'yes' if parsed else 'NO':<6} "
            f"{'yes' if fact else 'NO':<6} "
            f"{len(scheme_chunks):<7} "
            f"{'; '.join(present)}"
        )
        print(f"  groww: {code['reference_url']}")
        print(f"  official: {code['source_url']}")

    print()
    if failures:
        print("FAIL")
        for item in failures:
            print(f"  - {item}")
        return 1

    print("PASS")
    print(f"All {len(code_by_id)} Groww scheme URLs have fetch, parse, facts, and chunks.")
    print("No fetched page, fact, or chunk uses groww.in as its source.")
    return 0


def _collect_source_urls(fetch_rows, parse_rows, facts, chunks) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for document_id, row in fetch_rows.items():
        found.append((f"fetch:{document_id}", row.get("source_url") or ""))
        if row.get("final_url"):
            found.append((f"fetch-final:{document_id}", row["final_url"]))
    for document_id, row in parse_rows.items():
        found.append((f"parse:{document_id}", row.get("source_url") or ""))
    for scheme_id, row in facts.items():
        found.append((f"facts:{scheme_id}", row.get("source_url") or ""))
    for chunk in chunks:
        found.append((f"chunk:{chunk.get('chunk_id')}", chunk.get("source_url") or ""))
    return found


if __name__ == "__main__":
    sys.exit(main())
