"""Download the ten Groww scheme pages into data/raw/.

Targets come only from source_registry.json (schemes only). AMC scheme hosts
(hdfcfund.com, icicipruamc.com), AMFI/SEBI/CAMS refusal links, and any Groww URL
outside the ten are refused before a request is sent. Non-200 and transport
failures become gaps and do not stop the rest of the run. Playwright is used
only when a 200 HTML response has too little visible text. Raw files that belong
to no current target are deleted so an old AMC or process scrape cannot mix with
the Groww corpus.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable, Collection
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

from src.common.config import Settings, get_settings, is_citation_allowed, is_fetch_target
from src.common.constants import AMC_NO_FETCH_HOSTS
from src.common.schemas import SourceRegistry

REQUEST_INTERVAL_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 30.0
SHELL_VISIBLE_TEXT_LIMIT = 200
USER_AGENT = "RAG-Groww-fetch/0.1 (facts-only mutual-fund FAQ; offline ingest)"
    # Chromium needs a normal browser UA; client-rendered shells stay empty otherwise.
PLAYWRIGHT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_SETTLE_TIMEOUT_MS = 15_000
BROWSER_SETTLE_PAUSE_MS = 2_000
# Groww hydrates fund-detail cards after paint; Exclusive-of-GST marks the
# visitor-facing TER (base_expense_ratio) replacing the SSR total TER.
# Fail closed: never save HTML until this marker is present and the figure settles.
BROWSER_EXPENSE_HYDRATION_TIMEOUT_MS = 15_000
BROWSER_EXPENSE_STABLE_POLLS = 3
BROWSER_EXPENSE_STABLE_INTERVAL_MS = 500
EXPENSE_GST_MARKER = "Exclusive of GST"
MANIFEST_NAME = "fetch_manifest.json"
BROWSER_VIEWPORT = {"width": 1440, "height": 900}

Renderer = Literal["httpx", "playwright"]
DocumentKind = Literal["scheme", "shared"]
SleepFn = Callable[[float], None]
RendererFn = Callable[[str], str]


class FetchRecord(BaseModel):
    document_id: str
    kind: DocumentKind
    source_url: str
    final_url: str | None = None
    status_code: int | None = None
    fetched_at: str
    content_type: str | None = None
    path: str | None = None
    renderer: Renderer | None = None
    gap: str | None = None


class FetchTarget(BaseModel):
    document_id: str
    kind: DocumentKind
    source_url: str
    allowed: bool


def load_registry(settings: Settings | None = None) -> SourceRegistry:
    active = settings if settings is not None else get_settings()
    path = active.structured_dir / "source_registry.json"
    return SourceRegistry.model_validate(json.loads(path.read_text(encoding="utf-8")))


def iter_fetch_targets(registry: SourceRegistry) -> list[FetchTarget]:
    targets: list[FetchTarget] = []
    for scheme in registry.schemes:
        if scheme.source_url is None:
            continue
        targets.append(
            FetchTarget(
                document_id=scheme.scheme_id,
                kind="scheme",
                source_url=str(scheme.source_url),
                allowed=scheme.allowed,
            )
        )
    # Phase 0+: shared_documents must stay empty. Refusal links are constants, not fetch targets.
    if registry.shared_documents:
        raise ValueError(
            "source registry must not list shared_documents as fetch targets; "
            "AMFI/SEBI/CAMS are refusal links only"
        )
    return targets


def visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def is_html_shell(html: str, content_type: str | None) -> bool:
    """A 200 HTML response with fewer than 200 visible characters."""
    ctype = (content_type or "").lower()
    if "html" not in ctype and not _looks_like_html(html):
        return False
    return len(visible_text(html)) < SHELL_VISIBLE_TEXT_LIMIT


def is_amc_host(url: str) -> bool:
    host = (urlparse(url.strip()).hostname or "").lower().rstrip(".")
    return any(host == blocked or host.endswith("." + blocked) for blocked in AMC_NO_FETCH_HOSTS)


def refusal_gap(url: str, settings: Settings) -> str | None:
    """Reason to skip the request, or None when the URL may be fetched."""
    if is_amc_host(url):
        return "blocked_amc_host"
    if not is_fetch_target(url) or not is_citation_allowed(url, settings):
        return "not_allowed"
    return None


def is_pdf(content: bytes, content_type: str | None) -> bool:
    ctype = (content_type or "").lower()
    if "pdf" in ctype:
        return True
    return content[:5] == b"%PDF-"


def is_html_payload(content: bytes, content_type: str | None) -> bool:
    ctype = (content_type or "").lower()
    if "html" in ctype or "xhtml" in ctype:
        return True
    sample = content[:2000].decode("utf-8", errors="ignore").lstrip().lower()
    return sample.startswith("<!doctype html") or sample.startswith("<html")


def _looks_like_html(html: str) -> bool:
    sample = html.lstrip()[:200].lower()
    return sample.startswith("<!doctype html") or sample.startswith("<html")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_hydrated_expense_figure(page: object) -> str:
    """Return the expense % sitting with the Exclusive-of-GST note, or '' if absent."""
    return str(
        page.evaluate(  # type: ignore[attr-defined]
            """() => {
                const body = document.body?.innerText || '';
                const match = body.match(
                    /Expense\\s*ratio[\\s\\S]{0,120}?(\\d+(?:\\.\\d+)?\\s*%)[\\s\\S]{0,80}?Exclusive of GST/i
                );
                return match ? match[1].replace(/\\s+/g, '') : '';
            }"""
        )
        or ""
    )


def await_expense_hydration(page: object) -> None:
    """Hard gate: refuse to return until visitor-facing expense UI has settled.

    Groww briefly paints SSR total TER (e.g. 0.73%), then hydrates to base TER plus
    "Exclusive of GST & statutory charges" (e.g. 0.59%). Saving HTML before that swap
    poisons scheme_facts / answers. This wait fails closed — timeout raises; callers
    must not catch-and-continue into a raw write.
    """
    try:
        page.wait_for_selector(  # type: ignore[attr-defined]
            f"text={EXPENSE_GST_MARKER}",
            timeout=BROWSER_EXPENSE_HYDRATION_TIMEOUT_MS,
        )
    except Exception as exc:
        raise RuntimeError(
            "expense_ratio_hydration_timeout: Exclusive of GST never appeared; "
            "refusing to save SSR total TER"
        ) from exc

    previous = ""
    stable = 0
    for _ in range(BROWSER_EXPENSE_STABLE_POLLS * 4):
        current = _read_hydrated_expense_figure(page)
        if current and current == previous:
            stable += 1
            if stable >= BROWSER_EXPENSE_STABLE_POLLS - 1:
                return
        else:
            stable = 0
            previous = current
        page.wait_for_timeout(BROWSER_EXPENSE_STABLE_INTERVAL_MS)  # type: ignore[attr-defined]

    if previous:
        # GST marker is present and we saw a figure at least once — accept last read.
        return
    raise RuntimeError(
        "expense_ratio_hydration_timeout: expense figure next to Exclusive of GST "
        "never settled; refusing to save SSR total TER"
    )


def default_playwright_renderer(url: str) -> str:
    """Render a page with Chromium. Raises on missing Playwright or render failure."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("playwright is not installed") from exc

    timeout_ms = int(REQUEST_TIMEOUT_SECONDS * 1000)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                user_agent=PLAYWRIGHT_USER_AGENT,
                viewport=BROWSER_VIEWPORT,
            )
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            # SPA shells keep fetching after DOMContentLoaded; wait for body text.
            page.wait_for_function(
                f"() => (document.body?.innerText || '').trim().length >= {SHELL_VISIBLE_TEXT_LIMIT}",
                timeout=timeout_ms,
            )
            # Let client-side hydration finish so the saved DOM matches what a visitor sees.
            try:
                page.wait_for_load_state("networkidle", timeout=BROWSER_SETTLE_TIMEOUT_MS)
            except Exception:  # noqa: BLE001 - a busy page is still usable after the grace period
                pass
            # Fail closed: never save until base TER + Exclusive of GST is visible/stable.
            await_expense_hydration(page)
            page.wait_for_timeout(BROWSER_SETTLE_PAUSE_MS)
            return page.content()
        finally:
            browser.close()


def _clear_siblings(raw_dir: Path, document_id: str) -> None:
    for suffix in (".html", ".pdf"):
        path = raw_dir / f"{document_id}{suffix}"
        if path.exists():
            path.unlink()


def prune_stale_raw(raw_dir: Path, keep_ids: set[str]) -> list[str]:
    """Delete raw .html/.pdf files that belong to no registry target."""
    removed: list[str] = []
    for path in sorted(raw_dir.iterdir()):
        if path.is_file() and path.suffix in {".html", ".pdf"} and path.stem not in keep_ids:
            path.unlink()
            removed.append(path.name)
    return removed


def _write_bytes(raw_dir: Path, document_id: str, suffix: str, content: bytes) -> str:
    _clear_siblings(raw_dir, document_id)
    path = raw_dir / f"{document_id}{suffix}"
    path.write_bytes(content)
    return path.name


def _write_manifest(raw_dir: Path, records: list[FetchRecord]) -> Path:
    path = raw_dir / MANIFEST_NAME
    payload = [record.model_dump(mode="json") for record in records]
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _fetch_one(
    target: FetchTarget,
    *,
    settings: Settings,
    raw_dir: Path,
    client: httpx.Client,
    sleep: SleepFn,
    render_html: RendererFn,
    now: Callable[[], str],
    delay_before: bool,
    browser_kinds: frozenset[str] = frozenset(),
) -> tuple[FetchRecord, bool]:
    fetched_at = now()
    refusal = "not_allowed" if not target.allowed else refusal_gap(target.source_url, settings)
    if refusal is not None:
        _clear_siblings(raw_dir, target.document_id)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                fetched_at=fetched_at,
                gap=refusal,
            ),
            False,
        )

    if delay_before:
        sleep(REQUEST_INTERVAL_SECONDS)

    try:
        response = client.get(target.source_url)
    except httpx.TimeoutException:
        _clear_siblings(raw_dir, target.document_id)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                fetched_at=fetched_at,
                gap="timeout",
            ),
            True,
        )
    except httpx.HTTPError as exc:
        _clear_siblings(raw_dir, target.document_id)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                fetched_at=fetched_at,
                gap=f"transport_error:{type(exc).__name__}",
            ),
            True,
        )

    final_url = str(response.url)
    content_type = response.headers.get("content-type")
    if is_amc_host(final_url) or not is_citation_allowed(final_url, settings):
        _clear_siblings(raw_dir, target.document_id)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                final_url=final_url,
                status_code=response.status_code,
                fetched_at=fetched_at,
                content_type=content_type,
                gap="redirect_off_allowlist",
            ),
            True,
        )

    if response.status_code != 200:
        _clear_siblings(raw_dir, target.document_id)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                final_url=final_url,
                status_code=response.status_code,
                fetched_at=fetched_at,
                content_type=content_type,
                gap=f"http_{response.status_code}",
            ),
            True,
        )

    content = response.content
    if is_pdf(content, content_type):
        path = _write_bytes(raw_dir, target.document_id, ".pdf", content)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                final_url=final_url,
                status_code=200,
                fetched_at=fetched_at,
                content_type=content_type,
                path=path,
                renderer="httpx",
            ),
            True,
        )

    if is_html_payload(content, content_type):
        html = content.decode("utf-8", errors="replace")
        # Browser mode renders the page even when plain HTTP returned enough text, because a
        # client-side render can show different values than the server-sent HTML.
        if target.kind in browser_kinds or is_html_shell(html, content_type):
            try:
                rendered = render_html(final_url)
            except Exception as exc:
                _clear_siblings(raw_dir, target.document_id)
                detail = str(exc).strip() or type(exc).__name__
                return (
                    FetchRecord(
                        document_id=target.document_id,
                        kind=target.kind,
                        source_url=target.source_url,
                        final_url=final_url,
                        status_code=200,
                        fetched_at=fetched_at,
                        content_type=content_type,
                        gap=f"client_rendered_shell:{detail}",
                    ),
                    True,
                )
            if len(visible_text(rendered)) < SHELL_VISIBLE_TEXT_LIMIT:
                _clear_siblings(raw_dir, target.document_id)
                return (
                    FetchRecord(
                        document_id=target.document_id,
                        kind=target.kind,
                        source_url=target.source_url,
                        final_url=final_url,
                        status_code=200,
                        fetched_at=fetched_at,
                        content_type=content_type,
                        gap="client_rendered_shell",
                    ),
                    True,
                )
            path = _write_bytes(
                raw_dir,
                target.document_id,
                ".html",
                rendered.encode("utf-8"),
            )
            return (
                FetchRecord(
                    document_id=target.document_id,
                    kind=target.kind,
                    source_url=target.source_url,
                    final_url=final_url,
                    status_code=200,
                    fetched_at=fetched_at,
                    content_type="text/html; charset=utf-8",
                    path=path,
                    renderer="playwright",
                ),
                True,
            )

        path = _write_bytes(raw_dir, target.document_id, ".html", content)
        return (
            FetchRecord(
                document_id=target.document_id,
                kind=target.kind,
                source_url=target.source_url,
                final_url=final_url,
                status_code=200,
                fetched_at=fetched_at,
                content_type=content_type,
                path=path,
                renderer="httpx",
            ),
            True,
        )

    _clear_siblings(raw_dir, target.document_id)
    return (
        FetchRecord(
            document_id=target.document_id,
            kind=target.kind,
            source_url=target.source_url,
            final_url=final_url,
            status_code=200,
            fetched_at=fetched_at,
            content_type=content_type,
            gap="unsupported_content_type",
        ),
        True,
    )


def fetch_documents(
    *,
    settings: Settings | None = None,
    registry: SourceRegistry | None = None,
    client: httpx.Client | None = None,
    sleep: SleepFn = time.sleep,
    render_html: RendererFn | None = None,
    now: Callable[[], str] = utc_now_iso,
    browser_kinds: Collection[str] = (),
) -> list[FetchRecord]:
    active = settings if settings is not None else get_settings()
    source = registry if registry is not None else load_registry(active)
    raw_dir = active.raw_dir
    raw_dir.mkdir(parents=True, exist_ok=True)
    targets = iter_fetch_targets(source)
    prune_stale_raw(raw_dir, {target.document_id for target in targets})
    renderer = render_html if render_html is not None else default_playwright_renderer

    owns_client = client is None
    http = client or httpx.Client(
        timeout=REQUEST_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    records: list[FetchRecord] = []
    issued_request = False
    try:
        for target in targets:
            record, did_request = _fetch_one(
                target,
                settings=active,
                raw_dir=raw_dir,
                client=http,
                sleep=sleep,
                render_html=renderer,
                now=now,
                delay_before=issued_request,
                browser_kinds=frozenset(browser_kinds),
            )
            records.append(record)
            if did_request:
                issued_request = True
    finally:
        if owns_client:
            http.close()

    _write_manifest(raw_dir, records)
    return records


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Fetch the ten Groww scheme pages into data/raw/.")
    parser.add_argument(
        "--browser",
        action="store_true",
        default=True,
        help="render schemes in Chromium (default; required so expense TER matches the visitor UI)",
    )
    parser.add_argument(
        "--http-only",
        action="store_true",
        help="skip Playwright (debug only; can save wrong SSR total TER — never use in CI)",
    )
    args = parser.parse_args(argv)
    # Scheme pages always need Chromium: httpx alone captures SSR total TER before
    # Groww hydrates the visitor-facing base TER + Exclusive of GST.
    browser_kinds: tuple[str, ...] = () if args.http_only else ("scheme",)
    records = fetch_documents(browser_kinds=browser_kinds)
    saved = sum(1 for record in records if record.path)
    gaps = sum(1 for record in records if record.gap)
    print(f"Fetched {len(records)} documents: {saved} saved, {gaps} gaps.")
    print(f"Manifest: {get_settings().raw_dir / MANIFEST_NAME}")
    # Fail closed for corpus refresh: a hydration miss must not proceed to parse/commit.
    failed = [record for record in records if record.gap or not record.path]
    if failed:
        for record in failed:
            print(f"  FAIL {record.document_id}: {record.gap or 'missing_path'}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
