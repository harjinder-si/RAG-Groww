# Deployment Plan: Vercel (Frontend) + Railway (Backend)

Deploy the Mutual Fund FAQ Assistant as a **split stack** on two free services:

| Layer | Service | Role |
|-------|---------|------|
| Frontend | **Vercel** | Browser UI (static / Next.js) |
| Backend | **Railway** | RAG API + corpus + embeddings |

This plan is the deployment companion to [`architecture.md`](architecture.md) and [`implementation-plan.md`](implementation-plan.md). It does **not** change product rules (facts-only, Groww-only corpus, ≤3 sentences, one citation, fail closed).

---

## 1. Current state vs target

### Today (local)

```text
Browser → Streamlit (src/ui/app.py)
              └─ in-process Orchestrator.ask()
                    ├─ scheme_facts.json
                    └─ Chroma (data/vectorstore) + MiniLM
```

One process does UI + RAG. Architecture §3 already notes **optional FastAPI** when UI and backend separate.

### Target (Vercel + Railway)

```text
Browser → Vercel (Next.js / static SPA)
              │  HTTPS POST /api/ask  (CORS allowlisted)
              ▼
         Railway (FastAPI)
              └─ Orchestrator.ask()
                    ├─ bundled scheme_facts.json + chunks
                    └─ Chroma on persistent volume (or rebuilt at boot)
```

**Streamlit does not run on Vercel.** The UI must be rebuilt as a web frontend that calls a HTTP API. Streamlit can remain for local demos; production path is Vercel → Railway.

---

## 2. Free-tier constraints (design around these)

### Railway (backend)

| Constraint | Implication for this project |
|------------|------------------------------|
| Limited RAM / CPU on free/trial | Prefer **template + extractive** answers; treat Groq LLM as optional. MiniLM + Chroma must fit memory. |
| Ephemeral filesystem | Persist Chroma on a **Railway Volume**, or rebuild the index from committed `data/structured/*` on each deploy. |
| Cold starts | First request after idle may be slow (model load). Add `/health` + warm-up note in UI. |
| No Playwright at runtime | Ingestion stays offline / GitHub Actions. Runtime image **excludes** Playwright browsers. |
| Public HTTPS URL | Backend gets `*.up.railway.app` (or custom domain later). |

### Vercel (frontend)

| Constraint | Implication |
|------------|-------------|
| Serverless / static friendly | Ship UI as **Next.js App Router** (or Vite React) calling Railway; do **not** host Python RAG on Vercel. |
| Env for browser | Only expose `NEXT_PUBLIC_API_BASE_URL` (Railway origin). Never put `LLM_API_KEY` in Vercel. |
| CORS | Backend must allow the Vercel origin(s). |
| Preview deploys | Allow `*.vercel.app` previews in CORS **or** restrict CORS to production domain only. |

### Groq (optional LLM)

| Constraint | Implication |
|------------|-------------|
| Free-tier RPM / RPD / TPM | Keep structured/extractive path primary (same as `config.yaml`). Empty `LLM_API_KEY` is a valid production mode. |

---

## 3. Work breakdown

```text
Phase D0  API contract + FastAPI wrapper around Orchestrator
   │
   ▼
Phase D1  Frontend rebuild (Vercel-ready) matching product UI rules
   │
   ▼
Phase D2  Railway service (Dockerfile, volume, env, health)
   │
   ▼
Phase D3  Vercel project (env, CORS, production domain)
   │
   ▼
Phase D4  Hardening (rate limit, observability, CI smoke)
```

Do **not** deploy Streamlit to Vercel. Optionally keep `streamlit run src/ui/app.py` for local-only use until the new UI replaces it.

---

## 4. Phase D0 — Backend API (Railway-bound)

### Objective

Expose the existing Phase 2 pipeline over HTTP with **no second retrieval path**.

### Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Liveness; optionally report KB ready / chunk count |
| `GET` | `/ready` | Readiness: `scheme_facts.json` present + Chroma non-empty |
| `POST` | `/api/ask` | Single Q&A turn (stateless) |

### `POST /api/ask` contract

**Request**

```json
{
  "question": "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?"
}
```

**Response** (aligned with `AskResult` + `Answer`)

```json
{
  "intent": "factual_scheme",
  "retrieval_mode": "structured",
  "validated": true,
  "body": "The expense ratio of HDFC Mid Cap Fund Direct Growth is 0.59% (Exclusive of GST & statutory charges).",
  "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
  "last_updated": "2026-12-12",
  "formatted_text": "…optional display string with Source + footer…"
}
```

**Errors**

| HTTP | When |
|------|------|
| `400` | Empty / whitespace-only question |
| `503` | Knowledge base not ready (same semantics as Streamlit operator message) |
| `429` | Optional simple rate limit |
| `500` | Unexpected failure → safe refusal body preferred over stack traces |

PII / advisory / performance / out-of-scope remain **200** with policy answers (product fail-closed), not 4xx — matching today’s orchestrator behavior.

### Implementation notes

1. Add FastAPI app (e.g. `src/api/app.py`) that constructs one process-wide `Orchestrator` (lazy load MiniLM once).
2. Dependencies: add `fastapi`, `uvicorn[standard]`; keep `streamlit` optional/local.
3. Runtime deps **exclude** Playwright (ingestion-only).
4. CORS middleware: allow Vercel production URL (+ previews if desired).
5. Reuse `knowledge_base_status()` logic (or shared helper) for `/ready` and `503` on `/api/ask`.
6. Offline tests: `TestClient` fixtures calling `/api/ask` for one factual, one advisory, one KB-missing case.

### Exit criteria

- `POST /api/ask` returns Groww citation for a Mid Cap expense-ratio question with the **hydrated** TER (`0.59% (Exclusive of GST & statutory charges)` — not bare SSR `0.73%`).
- Advisory returns AMFI education URL; no advice wording.
- Empty KB → `503` with operator-safe message.
- Unit tests pass without network / paid LLM.

---

## 5. Phase D1 — Frontend for Vercel

### Objective

Recreate the **product surface** from architecture §10 and the current editorial Streamlit UI, talking only to Railway.

### Required UI elements

1. Title: Mutual Fund FAQ Assistant  
2. Visible disclaimer: `Facts-only. No investment advice.`  
3. Welcome / scope copy (10 Groww-backed HDFC & ICICI schemes)  
4. Three example questions (same as `EXAMPLE_QUESTIONS` in `src/ui/app.py`)  
5. Chat input + Ask  
6. Answer panel: body · single Source URL · `Last updated from sources: YYYY-MM-DD`  
7. Operator state when API `/ready` fails (mirror “Knowledge base not ready”)

### Stack recommendation

| Choice | Why |
|--------|-----|
| **Next.js (App Router) on Vercel** | Free hosting, HTTPS, previews, env wiring |
| Client-side fetch to Railway | Keeps secrets off Vercel; simple CORS model |
| No server-side LLM calls on Vercel | All RAG stays on Railway |

Alternative: Vite + React static export on Vercel — also fine if you prefer thinner tooling.

### Frontend env

```bash
NEXT_PUBLIC_API_BASE_URL=https://<railway-service>.up.railway.app
```

### UX rules to preserve

- Ephemeral chat (no login, no persistence).
- Never render return % from performance redirects.
- Never show raw stack traces; map `503` to operator copy.
- Single citation link only (from API `source_url`).

### Exit criteria

- Local Next.js → local FastAPI works end-to-end.
- Example buttons produce factual Groww answers.
- Advisory / performance paths show education / portal links without invented numbers.

---

## 6. Phase D2 — Railway backend deploy

### 6.1 Packaging

**Recommended: Dockerfile** (reproducible free-tier deploys)

```text
Image contents
├── src/                  # api + rag + ingestion helpers needed at runtime
├── data/structured/      # scheme_facts.json, chunks.json, registry (committed)
├── data/processed/       # optional; not required if structured is present
├── prompts/
├── config.yaml
├── requirements-runtime.txt   # no playwright
└── entrypoint: rebuild Chroma if empty → uvicorn
```

Suggested runtime requirements (illustrative):

```text
fastapi
uvicorn[standard]
httpx
pydantic
pyyaml
python-dotenv
chromadb
sentence-transformers
# beautifulsoup4 / playwright: ingestion only — omit from runtime image
```

### 6.2 Corpus on Railway

Committed today:

- `data/structured/scheme_facts.json`
- `data/structured/chunks.json`
- `data/structured/source_registry.json`

**Not** committed (`.gitignore`):

- `data/raw/*`
- `data/vectorstore/*`

**Two valid strategies**

| Strategy | How | Pros | Cons |
|----------|-----|------|------|
| **A. Rebuild Chroma at boot** | Entrypoint runs `python -m src.ingestion.embed_index` when collection empty | Simple; matches CI | Slow first boot; needs HF model download |
| **B. Railway Volume** | Mount volume at `data/vectorstore`; build once | Faster restarts | Must document volume path + one-time seed |

**Recommendation for free tier:** Strategy A on first boot + optional Volume (B) so cold rebuilds are rare. Pin `EMBEDDING_MODEL` and cache Hugging Face weights in the image or a volume under `/root/.cache/huggingface` if disk allows.

### 6.3 Railway service settings

| Setting | Value |
|---------|--------|
| Root / watch | Repo root |
| Start command | `uvicorn src.api.app:app --host 0.0.0.0 --port $PORT` |
| Health check | `GET /health` |
| Volume (optional) | Mount → `/app/data/vectorstore` |
| Public networking | Enable HTTPS URL |

### 6.4 Railway environment variables

| Variable | Required | Notes |
|----------|----------|-------|
| `LLM_API_KEY` or `GROQ_API_KEY` | Optional | Empty = template/extractive only |
| `LLM_MODEL` | Optional | Default from `config.yaml` |
| `LLM_BASE_URL` | Optional | Groq OpenAI-compatible URL |
| `EMBEDDING_MODEL` | Optional | Default MiniLM |
| `TOP_K` | Optional | Default `4` |
| `CORS_ORIGINS` | **Yes** | Comma-separated Vercel URLs |
| `PORT` | Set by Railway | Do not hardcode |

Never commit secrets. Set keys only in Railway’s dashboard.

### 6.5 Exit criteria

- Railway URL serves `GET /health` → 200.  
- `POST /api/ask` works from curl without Vercel.  
- After restart, KB still ready (volume) **or** auto-rebuild succeeds.  
- Logs show no Playwright / no AMC fetches at runtime.

---

## 7. Phase D3 — Vercel frontend deploy

### Steps

1. Create Vercel project from GitHub [`harjinder-si/RAG-Groww`](https://github.com/harjinder-si/RAG-Groww).
2. Set **Root Directory** to `frontend`. Framework preset: Next.js.
3. Set `NEXT_PUBLIC_API_BASE_URL` to the Railway public origin (no trailing slash), e.g. `https://thriving-fulfillment-production-3a3173db.up.railway.app`.
4. Deploy production; copy production URL into Railway:
   ```text
   CORS_ORIGINS=https://<vercel-domain>,http://localhost:3000
   ```
5. Redeploy / restart Railway so CORS picks up the new origin; smoke-test Ask from the live site.

**Reminder:** after every new Vercel production domain, update Railway `CORS_ORIGINS` (comma-separated). Never put `LLM_API_KEY` on Vercel.

### Vercel project layout (suggested monorepo)

```text
RAG-Groww/
├── frontend/          # Next.js app → Vercel root directory
├── src/               # Python API + RAG → Railway
├── data/structured/
├── docs/
└── ...
```

Configure:

- **Vercel Root Directory:** `frontend`  
- **Railway Root Directory:** repo root (Dockerfile)

### Exit criteria

- Production Vercel site loads disclaimer + examples.  
- Ask returns Mid Cap expense ratio with Groww source **and** GST-qualified visitor TER (`0.59%…`, not SSR `0.73%`).  
- Browser network tab shows calls only to Railway `/api/ask` (no Groq from the browser).

---

## 8. Phase D4 — Hardening on free tier

| Item | Action |
|------|--------|
| Rate limit | Simple per-IP token bucket on `/api/ask` (e.g. 30/min) to protect Groq + CPU |
| Request size | Cap `question` length (e.g. 500–1000 chars) |
| Timeouts | Frontend fetch timeout (~30–60s) for cold start + embed |
| Logging | Log intent + scheme_id + latency; **never** log PII-matched raw questions |
| CI | GitHub Actions: `unittest` + optional `curl` smoke against Railway staging |
| Corpus refresh | [`.github/workflows/refresh-corpus.yml`](../.github/workflows/refresh-corpus.yml): always `python -m src.ingestion.fetch --browser`; fail closed on expense hydration miss (no SSR total TER commits); then parse → extract → chunk → embed; commit structured/processed → redeploy Railway (rebuild Chroma) |
| Custom domains | Optional later: `api.…` → Railway, app → Vercel |

---

## 9. Security & compliance (deploy-time)

| Control | Deploy rule |
|---------|-------------|
| Secrets | `LLM_API_KEY` only on Railway |
| CORS | Explicit allowlist; no `*` in production |
| PII | Unchanged server-side guardrails |
| Citations | Still only allowlisted hosts from `config.yaml` |
| Ingestion | Not exposed as a public HTTP endpoint |
| AMC / Groww fetch | Not part of the serving path |
| Expense TER accuracy | Serving path reads committed snapshot only; snapshot must be Playwright-hydrated (GST clause). Never treat bare SSR total TER as production ground truth |

---

## 10. Local development mirroring production

```bash
# Terminal 1 — API (Railway-like)
uvicorn src.api.app:app --reload --port 8000

# Terminal 2 — UI (Vercel-like)
cd frontend && npm run dev
# NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

Keep Streamlit available until the Next.js UI reaches parity:

```bash
streamlit run src/ui/app.py
```

---

## 11. Deployment checklist

### Before first production cutover

- [ ] FastAPI `/health`, `/ready`, `/api/ask` implemented and tested offline  
- [ ] `requirements-runtime.txt` (or Docker) omits Playwright  
- [x] Frontend talks only to API; disclaimer + 3 examples + operator state (`frontend/`)  
- [ ] Railway service live; volume or boot-time embed verified  
- [ ] `CORS_ORIGINS` includes production Vercel URL  
- [ ] Vercel `NEXT_PUBLIC_API_BASE_URL` points at Railway  
- [ ] Smoke: factual · advisory · performance · empty question · KB-down  
- [ ] Smoke Mid Cap expense: body has `0.59%` + `Exclusive of GST` (not bare `0.73%`)  
- [ ] Confirm `.env` not in image/logs; GitHub secrets only where needed  

### After cutover

- [ ] Cold-start Ask succeeds within UI timeout  
- [ ] Corpus refresh workflow uses `fetch --browser`, fails closed on hydration miss → Railway redeploy path documented  
- [ ] README updated with production URLs and “run API + frontend” instructions  

---

## 12. Suggested implementation order (concrete PR sequence)

1. **PR: FastAPI wrapper** — `src/api/`, runtime requirements, TestClient tests.  
2. **PR: Dockerfile + Railway config** — healthcheck, env sample, boot embed.  
3. **PR: `frontend/` Next.js** — UI parity, example buttons, citation footer.  
4. **PR: Docs + README** — production URLs, CORS, free-tier notes.  
5. **Ops:** Create Railway + Vercel projects; wire env; smoke on production.

---

## 13. Out of scope for this deployment plan

- Equity / Debt / Cash split indexing (product/corpus gap; separate feature).  
- Scraping AMC sites or expanding beyond the 10 Groww URLs.  
- Auth / user accounts / stored chat history.  
- Paying for larger Railway instances unless free tier proves too small after D2.  
- Hosting Streamlit on Vercel.

---

## 14. Success definition

The public site on **Vercel** answers factual questions via **Railway** using the same orchestrator rules as local Streamlit: Groww-only facts, one citation, ≤3 sentences, policy refusals for advice / performance / PII / out-of-scope, and a clear operator state when the knowledge base is not ready — all within free-tier limits of both platforms.
