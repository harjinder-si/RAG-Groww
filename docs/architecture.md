# Architecture: Mutual Fund FAQ Assistant (Facts-Only RAG)

Source of truth for product scope: [`docs/problemStatement.md`](problemStatement.md).  
Implementation sequencing: [`docs/implementation-plan.md`](implementation-plan.md).

---

## 1. Purpose

This document defines the system architecture for a **lightweight, facts-only Retrieval-Augmented Generation (RAG)** FAQ assistant.

| Concern | Architectural stance |
|---------|----------------------|
| Scheme facts | Scraped from the **10 indexed Groww scheme URLs** only; cited back to that same URL |
| Advice / comparisons | Refused with a polite message + official education link (AMFI / SEBI / CAMS) |
| ELSS lock-in, statement download guides | **Out of corpus** — refuse; do not answer from ingested text |
| Performance / returns | Do not compute or quote returns; redirect to the official AMC portal or the scheme’s Groww page |
| AMC scheme sites | Not scraped for corpus facts (`hdfcfund.com`, `icicipruamc.com`) |

The system prioritizes **accuracy, compliance, and source transparency** over open-ended generative capability.

---

## 2. Design Principles

| Principle | Implication |
|-----------|-------------|
| Facts only | No advice, rankings, subjective comparisons, or return projections |
| Groww-only scheme corpus | Answers come only from the 10 indexed Groww pages |
| Source-backed | Every factual answer has exactly **one** citation URL (the Groww scheme page) |
| Bounded answers | Max **3 sentences** + required last-updated footer |
| Fail closed | Uncertain intent, missing context, or failed validation → polite refusal |
| Refuse out-of-corpus | ELSS lock-in, statement downloads, and other non-indexed topics are refused with an official link |
| Privacy by design | No PAN, Aadhaar, account numbers, OTPs, email, or phone |
| Lightweight | Small corpus, local-friendly stack, minimal UI |
| Deterministic where possible | Structured field extraction preferred over free-form generation |

---

## 3. High-Level Architecture

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                         Minimal Web UI (Streamlit)                       │
│  Welcome · 3 example questions · Disclaimer · Chat input · Citations     │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ in-process call (optional FastAPI later)
┌───────────────────────────────▼─────────────────────────────────────────┐
│                         Application Layer                                │
│  • Request validation (reject PII patterns)                              │
│  • Session-less Q&A (no user identity / personal data stored)            │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────────┐
│                         Query Orchestrator                               │
│  1. PII guardrail                                                        │
│  2. Intent classifier (factual | advisory | performance | out-of-scope)  │
│  3. Scheme + field resolver                                              │
│  4. Hybrid retriever (structured facts → vector chunks)                  │
│  5. Constrained answer generator                                         │
│  6. Formatter / validator (≤3 sentences · 1 URL · footer)                │
└───────────────┬─────────────────────────────┬───────────────────────────┘
                │                             │
    ┌───────────▼──────────┐      ┌───────────▼──────────┐
    │  Vector Store        │      │  Structured Store    │
    │  (Chroma / FAISS)    │      │  (JSON / SQLite)     │
    │  Groww page chunks   │      │  scheme facts table  │
    └───────────▲──────────┘      └───────────▲──────────┘
                │                             │
┌───────────────┴─────────────────────────────┴───────────────────────────┐
│                         Ingestion Pipeline (offline / batch)             │
│  Fetch → Parse → Extract facts → Chunk → Embed → Index                   │
│  Sources: the 10 Groww scheme URLs only                                  │
└─────────────────────────────────────────────────────────────────────────┘
```

### Dual retrieval strategy (within the Groww corpus)

1. **Structured fact lookup** — high-precision fields (expense ratio, exit load, min SIP / lumpsum, riskometer, benchmark, stamp duty, tax rules when present on the page, etc.).
2. **Semantic RAG** — descriptive content from the same Groww pages (investment objective, fund manager narrative, holdings summaries, RTA / contact blurbs) when no single structured field match is enough.

The orchestrator prefers structured facts when field resolution is high-confidence; otherwise it falls back to vector retrieval over chunks from the same 10 pages. It never retrieves “process” documents for ELSS or statement downloads — those intents are refused.

---

## 4. Recommended Tech Stack

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Language | Python 3.11+ | Fast iteration for RAG tooling |
| UI | Streamlit | Minimal UI: welcome, examples, disclaimer, chat |
| API (optional) | FastAPI | Clean split if UI and backend separate later |
| Fetch | `httpx` + BeautifulSoup; Playwright if JS-rendered | Groww pages may need careful HTML extraction |
| Chunking | Section-aware / atomic fact chunks | Preserve fees, risk, SIP, holdings sections |
| Embeddings | `sentence-transformers` (e.g. `all-MiniLM-L6-v2`) | Local-first for a small corpus |
| Vector DB | ChromaDB (default) or FAISS | File-backed, no heavy infra |
| Structured store | JSON (`scheme_facts.json`) or SQLite | Exact field answers + `last_updated` |
| LLM | Small hosted model (e.g. GPT-4o-mini) or local LLM | Constrained generation only; not open chat |
| Orchestration | Thin custom pipeline | Explicit compliance behavior over heavy frameworks |
| Config | `.env` + `config.yaml` | API keys, models, paths, `top_k` |
| Validation | Pydantic models | Contracts for scheme records, chunks, answers |

---

## 5. Repository Layout

```text
RAG-Groww/
├── docs/
│   ├── problemstatement.txt      # original brief
│   ├── problemStatement.md       # product context (source of truth)
│   ├── architecture.md           # this document
│   └── implementation-plan.md
├── data/
│   ├── raw/                      # fetched Groww HTML snapshots
│   ├── processed/                # cleaned text + section maps
│   ├── structured/               # scheme_facts.json (+ manifest)
│   └── vectorstore/              # Chroma / FAISS persistence
├── src/
│   ├── ingestion/
│   │   ├── schemes.py            # registry of the 10 Groww URLs
│   │   ├── fetch.py              # download scheme pages only
│   │   ├── parse.py              # HTML → clean text + sections
│   │   ├── extract_facts.py      # field extraction → structured store
│   │   ├── chunk.py
│   │   └── embed_index.py
│   ├── rag/
│   │   ├── guardrails.py         # PII + blocked-phrase checks
│   │   ├── classifier.py         # intent detection
│   │   ├── resolver.py           # scheme name resolution
│   │   ├── fields.py             # question → fact field mapping
│   │   ├── retriever.py          # hybrid structured + vector
│   │   ├── generator.py          # constrained LLM prompt
│   │   ├── formatter.py          # 3 sentences · 1 citation · footer
│   │   ├── orchestrator.py       # end-to-end ask()
│   │   └── llm.py
│   ├── ui/
│   │   └── app.py                # Streamlit UI
│   └── common/
│       ├── config.py
│       ├── schemas.py            # Pydantic models
│       └── constants.py          # disclaimer, education links, URL allowlist
├── prompts/
│   ├── answer_system.txt
│   ├── refuse_advisory.txt
│   ├── refuse_performance.txt
│   ├── refuse_out_of_scope.txt
│   ├── refuse_pii.txt
│   └── refuse_fallback.txt
├── tests/
├── config.yaml
├── .env.example
├── requirements.txt
└── README.md
```

---

## 6. Corpus & Data Model

### 6.1 In-scope scheme pages (scrape and cite)

These URLs are both the **fetch target** and the **`source_url`** on every scheme fact and chunk. No other Groww path is in scope. Matching AMC scheme pages are not fetched.

#### HDFC Mutual Fund

| Category | URL |
|----------|-----|
| Mid Cap | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| Small Cap | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| Large Cap | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| Silver ETF FoF | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| Multi Cap | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

#### ICICI Prudential Mutual Fund

| Category | URL |
|----------|-----|
| Small Cap | https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth |
| Large Cap | https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth |
| Silver ETF FoF | https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth |
| Mid Cap | https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth |
| Flexi Cap | https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth |

### 6.2 What is answered from the corpus

Facts that appear on the indexed Groww pages, including:

| Area | Examples |
|------|----------|
| Costs | Expense ratio, exit load, stamp duty |
| Tax (as published on page) | Capital gains tax rules stated on the scheme page |
| Investment minima | Min SIP; min lumpsum (1st / 2nd where published) |
| Risk & mandate | Riskometer, benchmark, investment objective |
| People & size | Fund manager(s), AUM, NAV |
| Portfolio | Holdings summary as published |
| Ops contacts | RTA (e.g. CAMS) and AMC contact details when present |

If a field is **not published** on the Groww page, the assistant reports it as unavailable. It does **not** backfill from AMC sites, blogs, or model memory.

### 6.3 What is refused (not ingested as answer corpus)

| Topic | Behavior |
|-------|----------|
| Advisory / “which is better” | Refuse + AMFI or SEBI education link |
| ELSS lock-in period | Refuse as out-of-corpus + SEBI / AMFI link |
| How to download capital gains / statements | Refuse as out-of-corpus + AMFI / CAMS / AMC link |
| Return calculation / projections | Performance path: link to AMC portal or Groww page; no numbers invented |

Official links used on refusals (AMFI, SEBI, CAMS, AMC portals) are **static redirect targets**. They are **not** scraped into the vector store for answering those topics.

### 6.4 Structured scheme record

```json
{
  "scheme_id": "hdfc-mid-cap-fund-direct-growth",
  "scheme_name": "HDFC Mid Cap Fund Direct Growth",
  "amc": "HDFC",
  "category": "Mid Cap",
  "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
  "facts": {
    "expense_ratio": "...",
    "exit_load": "...",
    "stamp_duty": "...",
    "tax_implication": "...",
    "min_sip": "...",
    "min_lumpsum": "...",
    "min_lumpsum_additional": "...",
    "riskometer": "...",
    "benchmark": "...",
    "investment_objective": "...",
    "fund_managers": "...",
    "aum": "...",
    "nav": "...",
    "rta": "...",
    "amc_contact": "..."
  },
  "last_updated": "YYYY-MM-DD",
  "fetched_at": "ISO-8601 timestamp"
}
```

Unpublished fields stay `null`. Extraction must never invent values.

### 6.5 Chunk metadata (vector store)

Each chunk stores:

| Field | Purpose |
|-------|---------|
| `chunk_id` | Stable id |
| `scheme_id`, `scheme_name`, `amc` | Scheme identity |
| `section` / `fact_type` | e.g. `fees`, `risk`, `holdings`, `objective`, `contacts` |
| `source_url` | Must be one of the ten Groww URLs |
| `last_updated` | Ingestion snapshot date |
| `content` | Text shown / packed into context |
| `embed_text` | Text used for embedding |

Rules:

- Drop marketing / comparative / speculative copy during indexing.
- Reject any chunk whose `source_url` is not one of the ten Groww URLs.
- Prefer atomic, section-aware chunks sized for the embedding model (e.g. soft max ~180 tokens for MiniLM).

### 6.6 Ingest manifest

```json
{
  "ingested_at": "ISO-8601",
  "schemes": [
    {
      "scheme_id": "hdfc-mid-cap-fund-direct-growth",
      "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
      "last_updated": "YYYY-MM-DD",
      "fetch_ok": true
    }
  ]
}
```

The answer footer date is the ingestion snapshot date (`YYYY-MM-DD`), not a live market tick.

---

## 7. Ingestion Pipeline

```text
Scheme URL registry (10 Groww URLs)
    → Fetch HTML snapshot (rate-limited; allowlist enforced)
    → Parse & sectionize (strip nav/ads; keep factual sections)
    → Extract structured facts → scheme_facts.json
    → Create text chunks with metadata
    → Embed chunks
    → Persist vector index
    → Write ingest_manifest.json
```

### Responsibilities

| Step | Behavior |
|------|----------|
| Registry | Only the 10 URLs in §6.1 are fetch targets |
| Fetch | Snapshot pages; store raw HTML for auditability; refuse AMC hosts |
| Parse | Strip chrome; keep fees, risk, SIP, holdings, contacts, objective |
| Extract | Map Groww fields → typed facts; leave missing fields `null` |
| Chunk | Section-aware, atomic facts; attach Groww `source_url` |
| Index | Rebuildable offline job |
| Refresh | Re-run ingestion after Groww layout or data changes; bump `last_updated` |

### Source policy (hard rules)

| Action | Allowed? |
|--------|----------|
| Scrape / index the 10 Groww URLs | Yes |
| Cite those Groww URLs on scheme answers | Yes |
| Scrape `hdfcfund.com` / `icicipruamc.com` for scheme facts | **No** |
| Scrape blogs, forums, other aggregators | **No** |
| Scrape AMFI / SEBI / CAMS to *answer* ELSS or statements | **No** (link-only on refusal) |
| Link to AMC portal / Groww on performance questions | Yes (no return math) |

---

## 8. Query-Time Pipeline

### 8.1 Sequence

```text
User question
  → PII scan → hard block if sensitive identifiers present
  → Intent classification
       ├─ advisory / comparison     → refusal + AMFI/SEBI education link
       ├─ performance / returns     → AMC portal or Groww page link; no numbers
       ├─ out-of-scope (ELSS, statements, unknown topics)
       │                             → refusal + AMFI/SEBI/CAMS link
       ├─ pii_sensitive             → refusal; do not echo matched PII
       └─ factual                   → continue
  → Scheme resolution (which of the 10 funds?)
  → Field resolution (expense ratio, exit load, …) when applicable
  → Hybrid retrieve
       ├─ Structured fact hit (preferred)
       └─ Top-k vector chunks from Groww pages (k ≈ 3–5)
  → Context pack (retrieved evidence only)
  → Constrained generation
  → Formatter validation
       • ≤ 3 sentences
       • exactly 1 citation URL (Groww scheme URL for factual answers)
       • footer: Last updated from sources: <YYYY-MM-DD>
  → Return to UI
```

### 8.2 Intent classes

| Intent | Action |
|--------|--------|
| `factual` | Answer from Groww corpus (structured or vector) |
| `advisory` | Refuse — “Should I invest…?”, “Which is better?” |
| `performance` | No return calc/compare; redirect to AMC portal or Groww page |
| `out_of_scope` | Refuse — ELSS lock-in, statement download guides, multi-scheme ranking, anything not in the 10 pages |
| `pii_sensitive` | Refuse; remind user not to share identifiers |

When classification is uncertain, **refuse**. Do not let the answer model “helpfully” invent advice or out-of-corpus process steps.

### 8.3 Classifier approach

Two-stage check:

1. **Rules / keywords** for obvious advisory (`should I`, `better`, `recommend`, `best fund`), performance (`return`, `CAGR`, `XIRR`), and out-of-scope (`ELSS`, `lock-in`, `capital gains statement`, `download statement`).
2. **Optional small LLM classify** with a **closed label set** if rules are inconclusive.

### 8.4 Scheme and field resolution

- Resolve the question to **at most one** of the ten schemes (name / alias / AMC + category cues).
- If two schemes are named (comparison), treat as **advisory / out-of-scope** — single-citation rule forbids multi-scheme answers.
- Map wording to structured fields where possible (`expense ratio`, `exit load`, `min SIP`, …).
- If no field match, fall back to vector retrieval over that scheme’s chunks (or refuse if no scheme resolved and the question is not a general in-corpus fact).

---

## 9. Generation & Response Contract

### 9.1 System constraints (prompt + post-validation)

1. Answer using **only** provided context.
2. Maximum **3 sentences** in the body.
3. Exactly **one** citation URL:
   - Factual scheme answer → the Groww scheme URL from evidence metadata
   - Refusal / performance redirect → the configured official link (AMFI, SEBI, CAMS, AMC portal, or Groww page)
4. Append footer: `Last updated from sources: <YYYY-MM-DD>`
5. No recommendations, rankings, or return math.
6. If context is insufficient → say the fact is unavailable; do not invent numbers.

### 9.2 Factual response shape

```text
<1–3 factual sentences>

Source: <Groww scheme URL>
Last updated from sources: <YYYY-MM-DD>
```

### 9.3 Advisory refusal template

```text
I can only share factual mutual fund information from the indexed scheme pages, not investment advice or recommendations.
For investor education, see: <AMFI_or_SEBI_link>
Last updated from sources: <YYYY-MM-DD>
```

### 9.4 Out-of-scope refusal template

```text
That topic is outside the indexed scheme pages this assistant covers.
For official guidance, see: <AMFI_SEBI_or_CAMS_link>
Last updated from sources: <YYYY-MM-DD>
```

### 9.5 Performance redirect template

```text
I cannot calculate, project, or compare scheme returns.
For official performance details, see: <AMC_portal_or_Groww_scheme_URL>
Last updated from sources: <YYYY-MM-DD>
```

Performance redirects may use:

- `https://www.hdfcfund.com` (or AMC factsheet / portal page)
- `https://www.icicipruamc.com` (or scheme factsheet if configured)
- The scheme’s Groww URL

Never scrape those AMC pages into the answer corpus; never quote return figures.

### 9.6 Post-generation validator

Programmatic checks before UI render:

| Check | Rule |
|-------|------|
| Sentence count | Body ≤ 3 sentences |
| Citation | Exactly one `http(s)` URL in the source slot (not invented by the model) |
| Footer | Present with parseable `YYYY-MM-DD` |
| Phrase blocklist | Reject `recommend`, `you should`, `better than`, etc. |
| Host allowlist | Factual citations must be one of the ten Groww URLs |

On failure: regenerate once with a stricter instruction; if still invalid, return a safe fallback refusal.

---

## 10. User Interface

Minimal Streamlit surface:

1. **Header** — Mutual Fund FAQ Assistant  
2. **Visible disclaimer** — `Facts-only. No investment advice.`  
3. **Welcome message** — short facts-only / corpus-scope explanation  
4. **Three example questions**, e.g.:
   - What is the expense ratio of HDFC Mid Cap Fund Direct Growth?
   - What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?
   - What is the riskometer classification of HDFC Large Cap Fund Direct Growth?
5. **Chat / Q&A input**
6. **Answer panel** — body + source + last-updated footer

No login, no profile, no document upload. Chat state is ephemeral (UI memory only; cleared on refresh).

---

## 11. Privacy, Security & Compliance

| Control | Implementation |
|---------|----------------|
| No PII collection | Stateless requests; do not store user identity |
| Input filters | Regex / detectors for PAN, Aadhaar, OTP-like codes, account numbers, email, phone |
| Logging | Do not log raw questions that match PII patterns |
| No advice | Classifier + prompt + validator triple gate |
| No return calculations | Performance intent short-circuits before retrieval/generation of numbers |
| Citation integrity | Citation URL comes from retrieved metadata or a configured refusal/redirect constant — never invented |
| Secrets | API keys only in `.env`; never committed |
| Fetch allowlist | Fetcher refuses hosts that are not the 10 Groww scheme URLs |

---

## 12. Runtime Components

### Offline (batch)

- Fetch / parse / extract / chunk / embed the 10 Groww pages  
- Rebuild structured store + vector index  
- Emit `ingest_manifest.json` with per-scheme `last_updated`

### Online (request path)

```text
classify → (refuse | retrieve → generate → validate) → display
```

Target latency: interactive (small corpus; typically a few seconds with a hosted LLM).

### Configuration knobs

| Knob | Role |
|------|------|
| `top_k` | Vector retrieval depth |
| Chunk size / overlap | Index quality vs noise |
| Embedding model | Local MiniLM by default |
| LLM model | Constrained answer + optional classify |
| Citation allowlist | `groww.in` limited to the ten scheme URLs for factual answers |
| Education / redirect URLs | AMFI, SEBI, CAMS, AMC portals for refusals and performance |
| `strict_structured_only` | Optional hardening flag for demos |

---

## 13. Testing Strategy

| Area | Examples |
|------|----------|
| Classifier | Advisory vs factual vs out-of-scope (ELSS, statements) golden set |
| Guardrails | PII strings rejected; matched values not echoed |
| Structured QA | Expense ratio / exit load / min SIP exact matches from fixtures |
| Vector QA | Objective / holdings / contacts answered only from Groww chunk fixtures |
| Formatter | Enforces 3-sentence + single citation + footer |
| Refusal | “Which fund is better?” → education link, no pick |
| Out-of-scope | “What is the ELSS lock-in?” → refusal + official link, no invented process |
| Performance | “What is 5Y return?” → redirect; no invented numbers |
| Citation allowlist | Non-Groww / non-configured URLs rejected on factual answers |
| Regression | Snapshot tests after re-ingest |

Prefer offline unit tests that do not call the network or a paid LLM. Live Groww fetches happen only when ingestion is run on purpose.

---

## 14. Known Limitations (by design)

- Corpus is limited to the **10 Groww scheme pages** in §6.1.
- Answers depend on a **static ingestion snapshot**, not live NAV ticks.
- **Single citation** per answer; multi-scheme questions cannot be answered with multiple sources.
- **ELSS lock-in** and **statement / capital gains download** guides are excluded from the answer corpus and refused.
- Groww HTML/layout changes can break parsers until ingestion is updated.
- Not a portfolio advisor, recommender, or return calculator.
- LLM may still hallucinate if validation is bypassed — **validator is mandatory**.
- A field missing on Groww stays unavailable; it is not filled from AMC websites.

---

## 15. Implementation Phases

### Phase 0 — Foundations

- Repo layout, `config.yaml`, disclaimer constants, URL allowlist  
- Scheme registry for the 10 Groww URLs  
- Pydantic contracts for scheme facts, chunks, answers  

### Phase 1 — Ingestion

- Fetch + parse the 10 Groww pages  
- Build structured `scheme_facts.json`  
- Chunk + embed into Chroma/FAISS  
- Write ingest manifest  

### Phase 2 — RAG core

- PII guardrails + intent classifier  
- Scheme / field resolvers  
- Hybrid retriever  
- Constrained generator + formatter / validator  
- Orchestrator `ask()` with refusal and performance paths  

### Phase 3 — UI

- Streamlit: welcome, 3 examples, always-visible disclaimer, Q&A  

### Phase 4 — Hardening

- Golden question suite (factual, advisory, out-of-scope, performance, PII)  
- README: setup, AMC/schemes, architecture summary, limitations  

---

## 16. Success Mapping (from Problem Statement)

| Success criterion | Architectural support |
|-------------------|------------------------|
| Accurate factual retrieval from the 10 URLs | Hybrid structured + vector retrieval over Groww-only corpus |
| Facts-only responses | Intent classifier + constrained prompt + phrase validator |
| Valid source citations | One URL from retrieved Groww metadata (or configured refusal/redirect link) |
| Proper refusal of advisory and out-of-scope | Dedicated refusal paths with AMFI / SEBI / CAMS links |
| Clean minimal UI | Streamlit with welcome, examples, always-visible disclaimer |

---

## 17. Component Contracts (summary)

| Component | Input | Output | Failure mode |
|-----------|-------|--------|--------------|
| `guardrails.check_pii` | Raw question | Pass / block | Block → PII refusal |
| `classifier` | Question | Intent label | Uncertain → refuse |
| `resolver` | Question | 0–1 `scheme_id` | 0 or 2+ → out-of-scope / refuse |
| `fields` | Question | 0–1 fact field | Multi-field → descriptive / vector path |
| `retriever` | Question + intent | Evidence or `None` | `None` → out-of-scope refusal |
| `generator` | Question + evidence | Candidate body | Empty / bad → retry or fallback |
| `formatter` | Candidate + allowed URLs | Validated answer text | Fail twice → safe refusal |
| `orchestrator.ask` | Question | Intent + formatted answer | Always returns a policy-compliant message |

---

## 18. Summary

The architecture is a **compliance-first, lightweight RAG system**:

1. **Offline** — ingest only the ten Groww scheme pages into structured facts and a vector index.  
2. **Online** — classify intent; refuse advice, performance math, and out-of-corpus topics; otherwise retrieve and generate under hard response contracts.  
3. **Always** — one citation, ≤3 sentences, last-updated footer, and no advisory bias.

Accuracy and transparency are enforced by pipeline design (allowlists, dual retrieval, validators, fail-closed refusals), not left solely to the LLM.
