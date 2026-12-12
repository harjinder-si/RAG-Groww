# Mutual Fund FAQ Assistant

**Facts-only. No investment advice.**

A lightweight RAG FAQ assistant that answers objective questions about **10 Groww scheme pages** for **HDFC Mutual Fund** and **ICICI Prudential Mutual Fund**. Answers are short, cite exactly one official URL, and refuse advice, return math, ELSS/statement guides, and personal data.

---

## Setup

Requires **Python 3.11+**.

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

macOS / Linux:

```bash
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

Copy `.env.example` to `.env`:

```bash
copy .env.example .env
```

Set `LLM_API_KEY` (or `GROQ_API_KEY`) for Groq `openai/gpt-oss-120b` if you want LLM classify/answer fallbacks. Leave the key empty to run **structured templates + extractive fallback only** (no paid LLM calls). Playwright is only needed when you **re-ingest** Groww pages; answering from the committed snapshot does not require a browser.

---

## Selected AMCs and schemes

Corpus = these **10 Groww URLs only**. AMC scheme pages are never scraped for answers.

### HDFC Mutual Fund

| Category | Scheme | Groww URL |
|----------|--------|-----------|
| Mid Cap | HDFC Mid Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| Small Cap | HDFC Small Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| Large Cap | HDFC Large Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| Silver ETF FoF | HDFC Silver ETF FOF Direct Growth | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| Multi Cap | HDFC Multi Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

### ICICI Prudential Mutual Fund

| Category | Scheme | Groww URL |
|----------|--------|-----------|
| Small Cap | ICICI Prudential Small Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth |
| Large Cap | ICICI Prudential Large Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth |
| Silver ETF FoF | ICICI Prudential Silver ETF FOF Direct Growth | https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth |
| Mid Cap | ICICI Prudential Mid Cap Direct Plan Growth | https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth |
| Flexi Cap | ICICI Prudential Flexi Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth |

---

## Architecture overview

1. **Groww-only corpus** — Offline ingestion fetches and indexes only the ten scheme pages above into structured facts (`scheme_facts.json`) and a Chroma collection (`mf_official_chunks`). AMFI / SEBI / CAMS URLs are **refusal redirects**, not answer documents.
2. **Hybrid retrieval** — Resolve the scheme first, then prefer structured scalars; use exact chunk metadata for holdings; use filtered MiniLM search only for descriptive “about” questions.
3. **Single citation** — Every reply is 1–3 sentences, one `Source:` URL, and `Last updated from sources: YYYY-MM-DD`.
4. **Policy refusals** — Advisory, performance, ELSS/statements, unknown funds, and PII short-circuit before inventing numbers or advice.

Docs: [`docs/architecture.md`](docs/architecture.md), [`docs/implementation-plan.md`](docs/implementation-plan.md), [`docs/problemStatement.md`](docs/problemStatement.md).

---

## Refresh the corpus

Re-run ingestion in this order after Groww layout or published facts change:

```bash
python -m src.ingestion.build_registry
python -m src.ingestion.fetch --browser
python -m src.ingestion.parse
python -m src.ingestion.extract_facts
python -m src.ingestion.chunk
python -m src.ingestion.embed_index
```

Scheme pages are rendered in Chromium so expense ratios match the visitor UI (base TER + Exclusive of GST), not the early SSR total TER. Fetch fails closed if that hydration never appears. Live Groww fetches happen only when you run this pipeline on purpose. Unit tests stay offline.

### Scheduled corpus refresh

GitHub Actions workflow [`.github/workflows/refresh-corpus.yml`](.github/workflows/refresh-corpus.yml) runs the same six steps above:

- **Schedule:** every day at **11:00 AM IST** (`cron: 30 5 * * *` → 05:30 UTC)
- **Manual run:** Actions → **Refresh corpus** → **Run workflow**
- **On failure:** the job stops at the first failing step (no partial silent success). Check the workflow logs; fix fetch/parse issues (often Groww DOM changes), then re-run manually.
- **Committed outputs:** `data/structured/*` and `data/processed/*` when they change (`chore: refresh Groww corpus snapshot`)
- **Not committed:** `data/raw/*` and `data/vectorstore/*` (gitignored). The workflow still runs `embed_index` in CI to verify indexing; after you pull an updated snapshot, rebuild the local Chroma index with:

```bash
python -m src.ingestion.embed_index
```

The schedule only runs once the repo is on GitHub with Actions enabled.

---

## Run the UI (Vercel / Next.js)

Production UI lives in [`frontend/`](frontend/) and calls the Railway API only (no Python on Vercel, no `LLM_API_KEY` in the browser).

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

| Variable | Purpose |
|----------|---------|
| `NEXT_PUBLIC_API_BASE_URL` | API origin (default: Railway production URL in `.env.example`) |

### Deploy frontend on Vercel

1. Root Directory = `frontend`
2. Set `NEXT_PUBLIC_API_BASE_URL=https://thriving-fulfillment-production-3a3173db.up.railway.app`
3. Deploy, then on Railway set:
   ```text
   CORS_ORIGINS=https://<vercel-domain>,http://localhost:3000
   ```
4. Restart Railway so CORS updates; smoke-test Ask from the live site.

Details: [`frontend/README.md`](frontend/README.md) and [`docs/deployment-plan.md`](docs/deployment-plan.md).

### Local Streamlit (optional)

```bash
streamlit run src/ui/app.py
```

Streamlit still loads the orchestrator in-process for local demos. Chat is ephemeral. Prefer Next.js → Railway for the production path.

## Run the API (Railway / local)

HTTP API for the Vercel frontend (see [`docs/deployment-plan.md`](docs/deployment-plan.md)):

```bash
uvicorn src.api.app:app --reload --port 8000
```

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Liveness |
| `GET` | `/ready` | Knowledge base ready? |
| `POST` | `/api/ask` | `{"question": "…"}` → body, source_url, last_updated |

**CORS (required after Vercel deploy):** set Railway `CORS_ORIGINS` to the production Vercel origin plus local Next.js:

```text
CORS_ORIGINS=https://<vercel-domain>,http://localhost:3000
```

Optional `LLM_API_KEY` enables Groq classify/answer fallbacks on Railway only; leave empty for template/extractive-only mode. Never put LLM keys in Vercel / `NEXT_PUBLIC_*`.

Docker (Railway):

```bash
docker build -t rag-groww-api .
docker run --rm -p 8000:8000 -e CORS_ORIGINS=http://localhost:3000 rag-groww-api
```

Live API: https://thriving-fulfillment-production-3a3173db.up.railway.app

---

## Tests

```bash
python -m unittest discover -s tests -v
```

Smoke / regression highlights:

- Phase 0–1 contracts and ingestion tests
- Phase 2 RAG / orchestrator golden tests
- Phase 3 UI smoke: `tests/test_ui_smoke.py`
- Phase D0 API: `tests/test_api.py`
- Phase 4 compliance: `tests/test_compliance_regression.py`

---

## Known limitations

- **10 schemes only** — other AMCs/funds (SBI, Axis, Parag Parikh, other HDFC/ICICI schemes) are out of corpus.
- **Unpublished Groww fields** stay unanswered as “not published” (e.g. lock-in on these Direct Growth pages).
- **Groww DOM / layout changes** can break fetch/parse until ingestion is updated.
- **Snapshot vs live NAV** — answers use the last ingestion snapshot, not live market ticks.
- **No investment advice** and **no return / SIP math** — performance questions redirect to an AMC portal, factsheet, or Groww page without quoting percentages.
- **ELSS lock-in** and **statement / capital-gains download** guides are excluded from the answer corpus and refused with an official link.
- **Single-citation rule** — one URL per answer; multi-scheme comparison questions are treated as advisory/out of policy, not multi-source essays.

---

## Disclaimer

```text
Facts-only. No investment advice.
```
