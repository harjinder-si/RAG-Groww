"""Phase 1 task 1.1: Groww-only fetch. Network is mocked."""

from __future__ import annotations

import inspect
import json
import tempfile
import unittest
from pathlib import Path

import httpx

import src.ingestion.fetch as fetch_mod
from src.common.config import Settings
from src.common.constants import AMFI_EDUCATION_URL, SCHEME_FACTSHEET_URLS, SCHEME_SOURCE_URLS
from src.common.schemas import PerformancePolicy, SchemeSource, SharedDocument, SourceRegistry
from src.ingestion.fetch import (
    EXPENSE_GST_MARKER,
    MANIFEST_NAME,
    REQUEST_INTERVAL_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    await_expense_hydration,
    default_playwright_renderer,
    fetch_documents,
    is_html_shell,
    iter_fetch_targets,
    visible_text,
)
from src.ingestion.schemes import build_source_registry

MID = "hdfc-mid-cap-fund-direct-growth"
LARGE = "hdfc-large-cap-fund-direct-growth"
FLEXI = "icici-prudential-flexi-cap-fund-direct-growth"
GROWW = "https://groww.in/mutual-funds/"

SHELL_HTML = """<!DOCTYPE html><html><head><title>x</title></head>
<body><div id="root"></div><noscript>Please enable JavaScript</noscript></body></html>"""

# A plain page with no SPA marker. Under 200 visible characters still counts as a shell.
SHORT_HTML = "<!DOCTYPE html><html><body><p>Hello</p></body></html>"

REAL_HTML = (
    "<!DOCTYPE html><html><body>"
    + ("Expense ratio is one percent. " * 20)
    + "</body></html>"
)

RENDERED_HTML = (
    "<!DOCTYPE html><html><body>"
    + ("Rendered expense ratio and exit load details. " * 10)
    + "</body></html>"
)


def _settings(tmp: Path) -> Settings:
    return Settings(
        raw_dir=tmp / "raw",
        processed_dir=tmp / "processed",
        structured_dir=tmp / "structured",
        vectorstore_dir=tmp / "vectorstore",
        chunk_min_tokens=400,
        chunk_max_tokens=800,
        top_k=4,
        strict_structured_only=False,
        llm_model="openai/gpt-oss-120b",
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        citation_allowlist=[
            "groww.in",
            "hdfcfund.com",
            "icicipruamc.com",
            "amfiindia.com",
            "sebi.gov.in",
            "camsonline.com",
        ],
    )


def _scheme(scheme_id: str, source_url: str | None = None) -> SchemeSource:
    url = source_url if source_url is not None else GROWW + scheme_id
    return SchemeSource(
        scheme_id=scheme_id,
        scheme_name=scheme_id.replace("-", " ").title(),
        amc="HDFC" if scheme_id.startswith("hdfc") else "ICICI Prudential",
        category="Mid Cap",
        reference_url=url,
        source_url=url,
        source_type="groww_page",
        allowed=True,
        gap=None,
        performance=PerformancePolicy(factsheet_url=SCHEME_FACTSHEET_URLS[scheme_id]),
    )


def _registry(*scheme_ids: str) -> SourceRegistry:
    return SourceRegistry(
        schemes=[_scheme(scheme_id) for scheme_id in scheme_ids],
        shared_documents=[],
    )


def _html_handler(requested: list[str] | None = None, body: str = REAL_HTML):
    def handler(request: httpx.Request) -> httpx.Response:
        if requested is not None:
            requested.append(str(request.url))
        return httpx.Response(
            200,
            text=body,
            headers={"content-type": "text/html; charset=utf-8"},
            request=request,
        )

    return handler


def _run(settings: Settings, registry: SourceRegistry, handler, **kwargs):
    sleeps: list[float] = kwargs.pop("sleeps", [])
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        return fetch_documents(
            settings=settings,
            registry=registry,
            client=client,
            sleep=sleeps.append,
            now=lambda: "2026-12-01T10:00:00Z",
            **kwargs,
        )


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rag-groww-fetch-"))
        self.settings = _settings(self.tmp)

    def test_constants_match_the_plan(self) -> None:
        self.assertEqual(REQUEST_INTERVAL_SECONDS, 1.0)
        self.assertEqual(REQUEST_TIMEOUT_SECONDS, 30.0)

    def test_real_registry_targets_are_exactly_the_ten_groww_pages(self) -> None:
        targets = iter_fetch_targets(build_source_registry())
        self.assertEqual(len(targets), 10)
        self.assertEqual([t.source_url for t in targets], list(SCHEME_SOURCE_URLS))
        self.assertTrue(all(t.kind == "scheme" for t in targets))
        for target in targets:
            self.assertNotIn("hdfcfund.com", target.source_url)
            self.assertNotIn("icicipruamc.com", target.source_url)
            self.assertNotIn("amfiindia.com", target.source_url)
            self.assertNotIn("sebi.gov.in", target.source_url)
            self.assertTrue(target.allowed)

    def test_shared_documents_in_registry_are_rejected(self) -> None:
        registry = SourceRegistry(
            schemes=[_scheme(MID)],
            shared_documents=[
                SharedDocument(
                    document_id="amfi-investor-education",
                    purpose="refusal_education",
                    title="AMFI",
                    source_url=AMFI_EDUCATION_URL,
                    source_type="amfi",
                    allowed=True,
                )
            ],
        )
        with self.assertRaises(ValueError):
            iter_fetch_targets(registry)

    def test_html_saved_with_manifest_fields_and_rate_limit(self) -> None:
        registry = _registry(MID, LARGE)
        requested: list[str] = []
        sleeps: list[float] = []
        records = _run(self.settings, registry, _html_handler(requested), sleeps=sleeps)

        self.assertEqual(requested, [GROWW + MID, GROWW + LARGE])
        self.assertEqual(sleeps, [REQUEST_INTERVAL_SECONDS])
        self.assertEqual([r.path for r in records], [f"{MID}.html", f"{LARGE}.html"])
        for record in records:
            self.assertEqual(record.renderer, "httpx")
            self.assertIsNone(record.gap)
            self.assertTrue((self.settings.raw_dir / record.path).is_file())

        manifest = json.loads((self.settings.raw_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(len(manifest), 2)
        for row in manifest:
            self.assertEqual(row["fetched_at"], "2026-12-01T10:00:00Z")
            self.assertEqual(row["renderer"], "httpx")
            self.assertTrue(row["final_url"])

    def test_amc_scheme_hosts_are_refused_before_any_request(self) -> None:
        amc_pages = [
            "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct",
            "https://www.icicipruamc.com/mutual-fund/equity-funds/icici-prudential-flexicap-fund/1822",
            SCHEME_FACTSHEET_URLS[FLEXI],
        ]
        schemes = [_scheme(MID, amc_pages[0]), _scheme(FLEXI, amc_pages[1]), _scheme(LARGE, amc_pages[2])]
        registry = SourceRegistry(schemes=schemes, shared_documents=[])
        requested: list[str] = []
        records = _run(self.settings, registry, _html_handler(requested))

        self.assertEqual(requested, [])
        self.assertEqual([r.gap for r in records], ["blocked_amc_host"] * 3)
        self.assertTrue(all(r.path is None for r in records))

    def test_groww_url_outside_the_ten_is_refused(self) -> None:
        other = "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-growth"
        # The schema already rejects this URL, so bypass validation to test the fetcher itself.
        bad = SchemeSource.model_construct(**{**_scheme(MID).model_dump(), "source_url": other})
        registry = SourceRegistry.model_construct(schemes=[bad], shared_documents=[])
        requested: list[str] = []
        records = _run(self.settings, registry, _html_handler(requested))

        self.assertEqual(requested, [])
        self.assertEqual(records[0].gap, "not_allowed")
        self.assertIsNone(records[0].path)

    def test_non_200_is_gap_and_next_url_still_saved(self) -> None:
        registry = _registry(MID, LARGE)

        def handler(request: httpx.Request) -> httpx.Response:
            if MID in str(request.url):
                return httpx.Response(404, text="missing", request=request)
            return _html_handler()(request)

        records = _run(self.settings, registry, handler)
        self.assertEqual(records[0].gap, "http_404")
        self.assertIsNone(records[0].path)
        self.assertFalse((self.settings.raw_dir / f"{MID}.html").exists())
        self.assertEqual(records[1].path, f"{LARGE}.html")

    def test_transport_error_and_timeout_are_gaps_and_do_not_abort(self) -> None:
        registry = _registry(MID, FLEXI, LARGE)

        def handler(request: httpx.Request) -> httpx.Response:
            if MID in str(request.url):
                raise httpx.ConnectError("refused", request=request)
            if FLEXI in str(request.url):
                raise httpx.ReadTimeout("slow", request=request)
            return _html_handler()(request)

        records = _run(self.settings, registry, handler)
        self.assertTrue(records[0].gap.startswith("transport_error:"))
        self.assertEqual(records[1].gap, "timeout")
        self.assertEqual(records[2].path, f"{LARGE}.html")

    def test_redirect_off_allowlist_is_gap(self) -> None:
        registry = _registry(MID)

        def handler(request: httpx.Request) -> httpx.Response:
            if GROWW + MID in str(request.url):
                return httpx.Response(
                    302,
                    headers={"location": "https://groww.in/blog/best-mutual-funds"},
                    request=request,
                )
            return httpx.Response(200, text="should not save", request=request)

        records = _run(self.settings, registry, handler)
        self.assertEqual(records[0].gap, "redirect_off_allowlist")
        self.assertIsNone(records[0].path)
        self.assertEqual(list(self.settings.raw_dir.glob(f"{MID}.*")), [])

    def test_redirect_to_amc_page_is_gap(self) -> None:
        registry = _registry(MID)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host.endswith("groww.in"):
                return httpx.Response(
                    302,
                    headers={"location": "https://www.hdfcfund.com/mutual-funds/factsheets"},
                    request=request,
                )
            return httpx.Response(200, text=REAL_HTML, request=request)

        records = _run(self.settings, registry, handler)
        self.assertEqual(records[0].gap, "redirect_off_allowlist")
        self.assertIsNone(records[0].path)

    def test_short_html_uses_playwright_fallback(self) -> None:
        registry = _registry(FLEXI)
        rendered_urls: list[str] = []

        def render(url: str) -> str:
            rendered_urls.append(url)
            return RENDERED_HTML

        for body in (SHELL_HTML, SHORT_HTML):
            rendered_urls.clear()
            records = _run(
                self.settings, registry, _html_handler(body=body), render_html=render
            )
            self.assertEqual(rendered_urls, [GROWW + FLEXI])
            self.assertEqual(records[0].renderer, "playwright")
            saved = (self.settings.raw_dir / records[0].path).read_text(encoding="utf-8")
            self.assertIn("Rendered expense ratio", saved)

    def test_full_html_does_not_call_playwright(self) -> None:
        registry = _registry(MID)

        def render(url: str) -> str:
            raise AssertionError("playwright must not run for a full page")

        records = _run(self.settings, registry, _html_handler(), render_html=render)
        self.assertEqual(records[0].renderer, "httpx")

    def test_browser_mode_renders_scheme_pages_even_when_http_has_full_text(self) -> None:
        registry = _registry(MID, LARGE)
        rendered_urls: list[str] = []

        def render(url: str) -> str:
            rendered_urls.append(url)
            return RENDERED_HTML

        records = _run(
            self.settings,
            registry,
            _html_handler(),
            render_html=render,
            browser_kinds=("scheme",),
        )
        by_id = {r.document_id: r for r in records}
        self.assertEqual(rendered_urls, [GROWW + MID, GROWW + LARGE])
        self.assertEqual(by_id[MID].renderer, "playwright")
        self.assertEqual(by_id[LARGE].renderer, "playwright")
        saved = (self.settings.raw_dir / by_id[MID].path).read_text(encoding="utf-8")
        self.assertIn("Rendered expense ratio", saved)

    def test_renderer_failure_is_shell_gap_and_others_continue(self) -> None:
        registry = _registry(FLEXI, LARGE)

        def handler(request: httpx.Request) -> httpx.Response:
            body = SHELL_HTML if FLEXI in str(request.url) else REAL_HTML
            return _html_handler(body=body)(request)

        records = _run(
            self.settings,
            registry,
            handler,
            render_html=lambda url: (_ for _ in ()).throw(RuntimeError("no browser")),
        )
        by_id = {r.document_id: r for r in records}
        self.assertTrue(by_id[FLEXI].gap.startswith("client_rendered_shell"))
        self.assertEqual(by_id[LARGE].path, f"{LARGE}.html")
        self.assertIsNone(by_id[LARGE].gap)

    def test_stale_amc_raw_files_are_deleted(self) -> None:
        raw = self.settings.raw_dir
        raw.mkdir(parents=True)
        stale = raw / "statements-and-capital-gains.html"
        stale.write_text("<html>hdfcfund request statement</html>", encoding="utf-8")
        stale_pdf = raw / "old-amc-factsheet.pdf"
        stale_pdf.write_bytes(b"%PDF-1.4")
        registry = _registry(MID)
        _run(self.settings, registry, _html_handler())

        self.assertFalse(stale.exists())
        self.assertFalse(stale_pdf.exists())
        self.assertTrue((raw / f"{MID}.html").is_file())
        self.assertTrue((raw / MANIFEST_NAME).is_file())

    def test_second_run_overwrites_same_path(self) -> None:
        registry = _registry(MID)
        bodies = [REAL_HTML.replace("Expense", "First"), REAL_HTML.replace("Expense", "Second")]

        def handler(request: httpx.Request) -> httpx.Response:
            return _html_handler(body=bodies.pop(0))(request)

        with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
            kwargs = dict(
                settings=self.settings,
                registry=registry,
                client=client,
                sleep=lambda _: None,
                now=lambda: "2026-12-01T10:00:00Z",
            )
            first = fetch_documents(**kwargs)
            second = fetch_documents(**kwargs)

        path = self.settings.raw_dir / first[0].path
        self.assertEqual(first[0].path, second[0].path)
        self.assertEqual(len(list(self.settings.raw_dir.glob(f"{MID}.*"))), 1)
        self.assertIn("Second", path.read_text(encoding="utf-8"))

    def test_gap_run_removes_stale_sibling(self) -> None:
        self.settings.raw_dir.mkdir(parents=True)
        stale = self.settings.raw_dir / f"{MID}.html"
        stale.write_text(REAL_HTML, encoding="utf-8")
        registry = _registry(MID)

        records = _run(
            self.settings,
            registry,
            lambda request: httpx.Response(403, text="denied", request=request),
        )
        self.assertEqual(records[0].gap, "http_403")
        self.assertFalse(stale.exists())

    def test_shell_detection_helpers(self) -> None:
        self.assertTrue(is_html_shell(SHELL_HTML, "text/html"))
        self.assertTrue(is_html_shell(SHORT_HTML, "text/html"))
        self.assertFalse(is_html_shell(REAL_HTML, "text/html"))
        self.assertGreaterEqual(len(visible_text(REAL_HTML)), 200)

    def test_expense_hydration_wait_is_required_not_fail_open(self) -> None:
        """Renderer must call the hard GST gate; a miss must raise (never except:pass + save)."""
        source = inspect.getsource(default_playwright_renderer)
        self.assertIn("await_expense_hydration", source)
        # The old fail-open pattern swallowed GST timeout and still returned content.
        self.assertNotRegex(
            source,
            r"wait_for_selector\(\s*[\"']text=Exclusive of GST[\"'].*?except Exception.*?pass",
            "GST wait must not be wrapped in except:pass",
        )
        gate_source = inspect.getsource(await_expense_hydration)
        self.assertIn(EXPENSE_GST_MARKER, gate_source)
        self.assertIn("expense_ratio_hydration_timeout", gate_source)
        self.assertIn("raise RuntimeError", gate_source)

    def test_await_expense_hydration_raises_when_gst_never_appears(self) -> None:
        class FakePage:
            def wait_for_selector(self, *_args, **_kwargs):
                raise TimeoutError("selector not found")

            def wait_for_timeout(self, *_args, **_kwargs):
                return None

            def evaluate(self, *_args, **_kwargs):
                return ""

        with self.assertRaises(RuntimeError) as ctx:
            await_expense_hydration(FakePage())
        self.assertIn("expense_ratio_hydration_timeout", str(ctx.exception))

    def test_await_expense_hydration_accepts_stable_gst_figure(self) -> None:
        class FakePage:
            def __init__(self) -> None:
                self.calls = 0

            def wait_for_selector(self, selector, **_kwargs):
                if EXPENSE_GST_MARKER not in selector:
                    raise AssertionError(f"expected GST marker in {selector!r}")

            def wait_for_timeout(self, *_args, **_kwargs):
                return None

            def evaluate(self, *_args, **_kwargs):
                self.calls += 1
                return "0.59%"

        await_expense_hydration(FakePage())

    def test_hydration_failure_is_gap_and_does_not_save_html(self) -> None:
        registry = _registry(MID)

        def render(_url: str) -> str:
            raise RuntimeError(
                "expense_ratio_hydration_timeout: Exclusive of GST never appeared; "
                "refusing to save SSR total TER"
            )

        records = _run(
            self.settings,
            registry,
            _html_handler(),
            render_html=render,
            browser_kinds=("scheme",),
        )
        self.assertTrue(records[0].gap and "expense_ratio_hydration" in records[0].gap)
        self.assertIsNone(records[0].path)
        self.assertFalse((self.settings.raw_dir / f"{MID}.html").exists())

    def test_cli_defaults_to_browser_kinds_for_schemes(self) -> None:
        """Corpus refresh must not quietly use httpx-only SSR snapshots."""
        source = inspect.getsource(fetch_mod.main)
        self.assertIn('browser_kinds', source)
        self.assertIn('"scheme"', source)
        self.assertIn("SystemExit", source)


if __name__ == "__main__":
    unittest.main()
