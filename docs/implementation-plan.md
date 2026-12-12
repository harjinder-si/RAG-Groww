# Implementation Plan: Mutual Fund FAQ Assistant (Facts-Only RAG)

This plan implements [`docs/architecture.md`](architecture.md), which follows [`docs/problemStatement.md`](problemStatement.md).

**Product stance**

- Scheme facts are scraped from the **10 Groww URLs** and cited back to those URLs.
- **ELSS lock-in** and **statement / capital-gains download** guides are **out of corpus** — refuse with an official link (AMFI / SEBI / CAMS). Do **not** ingest those pages as answer corpus.
- Performance questions redirect to an **AMC portal or Groww page** and quote **no returns**.
- HDFC / ICICI AMC scheme pages are **not scraped** for corpus facts.

**Repo note**

The tree already has Phase 0–2 code and data that still treat AMFI/SEBI pages as a process answer corpus (`factual_process`, shared chunks). This plan **realigns** that work to the architecture above: Groww-only index, policy refusals for ELSS/statements, then UI and hardening.

---

## 1. Rules For Every Phase

1. **Scheme source is the ten Groww URLs.** Fetch, parse, extract, chunk, embed, and cite those pages only. A missing Groww field stays `null`. Do not fill it from an AMC page.
2. **Do not scrape AMC scheme pages.** The fetcher refuses `hdfcfund.com` and `icicipruamc.com` before any request.
3. **Refusal links are static, not corpus.** AMFI, SEBI, and CAMS URLs are used only on refusal / education redirects. They are not fetch targets and must not appear as chunk `source_url` values in the answer index.
4. **One citation, three sentences.** Every answer has exactly one URL and the footer `Last updated from sources: YYYY-MM-DD`.
5. **Fail closed.** Uncertain intent, missing context, or a failed validator → polite refusal with an official link. Do not invent numbers or advice.
6. **No personal data.** Block PAN, Aadhaar, account numbers, OTPs, emails, and phone numbers. Do not log or echo the matched value.
7. **Offline tests.** Each phase ships `python -m unittest` tests that do not call the network or a paid LLM. Live Groww fetches happen only when ingestion is run on purpose.

---

## 2. Phase Map

```text
Phase 0  Foundations and source contracts (realign to Groww-only)
   │
   ▼
Phase 1  Ingestion of the 10 Groww pages only
   │     1.1 Registry → 1.2 Fetch → 1.3 Parse → 1.4 Extract → 1.5 Chunk → 1.6 Embed
   ▼
Phase 2  Query pipeline (realign intents + retrieval)
   │     2.1 Guardrails → 2.2 Classifier → 2.3 Resolver/Fields
   │     → 2.4 Retriever → 2.5 Generator → 2.6 Formatter → 2.7 Orchestrator
   ▼
Phase 3  Minimal Streamlit UI
   │
   ▼
Phase 4  Hardening, evaluation, README
```

| Phase | Architecture sections | Primary artifacts |
|-------|----------------------|-------------------|
| 0 | §5, §6, §12 | `config.yaml`, `src/common/*`, `src/ingestion/schemes.py` |
| 1 | §6, §7 | `src/ingestion/{fetch,parse,extract_facts,chunk,embed_index}.py`, `data/*` |
| 2 | §8, §9, §11, §17 | `src/rag/*`, `prompts/*` |
| 3 | §10 | `src/ui/app.py` |
| 4 | §13, §14, §16 | Golden / regression tests, `README.md` |

---

## 3. Corpus This Plan Ingests

### Scheme pages (scrape and cite) — the only answer corpus

| Scheme | Groww URL |
|--------|-----------|
| HDFC Mid Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| HDFC Small Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| HDFC Large Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| HDFC Silver ETF FOF Direct Growth | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| HDFC Multi Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |
| ICICI Prudential Small Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth |
| ICICI Prudential Large Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth |
| ICICI Prudential Silver ETF FOF Direct Growth | https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth |
| ICICI Prudential Mid Cap Direct Plan Growth | https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth |
| ICICI Prudential Flexi Cap Fund Direct Growth | https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth |

### Refusal / redirect links (constants only — never fetched)

| Use | URL |
|-----|-----|
| Investor education (advisory / generic out-of-scope) | https://www.amfiindia.com/investor |
| Investor education / PII reminder | https://investor.sebi.gov.in/ |
| ELSS out-of-scope pointer | https://investor.sebi.gov.in/elss.html |
| Statement / RTA pointer (when useful) | CAMS or AMC help URL configured in constants |
| Performance — HDFC | https://www.hdfcfund.com (or configured factsheet / portal page) |
| Performance — ICICI | https://www.icicipruamc.com (or configured factsheet / portal page) |
| Performance fallback | The named scheme’s Groww URL |

---

## 4. Phase 0 — Foundations and Source Contracts

### Objective

Make contracts match the architecture **before** rebuilding the index: Groww-only fetch targets, expanded fact schema, refusal links as constants (not shared documents in the corpus).

### Current-state gap

- `PROCESS_SOURCE_URLS` / `SharedDocument` rows still treat AMFI/SEBI as ingestible process docs.
- `SchemeFacts` is narrower than architecture §6.4.
- Intent model still includes `factual_process`.

### Tasks

#### 0.1 Citation and fetch rules (`src/common/constants.py`, `src/common/config.py`, `config.yaml`)

- Keep `groww.in` citable **only** for the ten scheme URLs. Any other Groww path stays denied.
- Keep AMC hosts (`hdfcfund.com`, `icicipruamc.com`) **citation-allowed for performance redirects**, but **not** fetch targets.
- Remove AMFI / SEBI / CAMS from the **fetch** registry. Keep their URLs as named constants for refusals.
- Update `citation_allowlist` so factual answers are constrained to the ten Groww URLs; policy answers may use the configured education / portal / CAMS links.
- Keep `top_k` in 3..5. Chunk bounds stay fact-sized (soft max ~180 words for MiniLM).

#### 0.2 Scheme registry (`src/ingestion/schemes.py`, `src/ingestion/build_registry.py`)

- Registry lists **exactly 10 schemes**, each with Groww `source_url`.
- Drop `shared_documents` from the **ingest** registry (or keep them only as non-fetch metadata if useful for tests — they must not be fetch targets).
- Keep optional `performance` redirect URL per scheme / AMC (portal or factsheet). `quotes_numbers: false`.
- `python -m src.ingestion.build_registry` rewrites `data/structured/source_registry.json` with 10 schemes and **zero** process fetch targets.

#### 0.3 Schemas (`src/common/schemas.py`)

Expand `SchemeFacts` toward architecture §6.4 (null when unpublished):

| Field | Notes |
|-------|--------|
| `expense_ratio`, `exit_load`, `stamp_duty`, `tax_implication` | Costs / tax as on page |
| `min_sip`, `min_lumpsum`, `min_lumpsum_additional` | 1st / 2nd lumpsum where published |
| `riskometer`, `benchmark`, `investment_objective` | Risk & mandate |
| `fund_managers`, `aum`, `nav` | People & size |
| `rta`, `amc_contact` | Ops contacts |
| Holdings | Prefer chunk / section text if too long for a single scalar |

Also:

- `Answer` still enforces 1–3 sentences, no URL in the body, one allowlisted `source_url`.
- Scheme records validate only when `source_url` is one of the ten Groww URLs.
- Chunk `kind` is scheme-only for the answer index (no `shared` process chunks in the production index).
- Remove or stop using `FactType` values that exist only for process answers (`elss_lock_in`, `statements`, `capital_gains`, `education`) in the ingest path.

#### 0.4 Intent contract (`src/rag/models.py`)

Closed online labels:

| Intent | Meaning |
|--------|---------|
| `factual` (or keep `factual_scheme`) | Answer from Groww corpus |
| `advisory` | Refuse + education link |
| `performance` | Redirect; no return math |
| `out_of_scope` | Refuse (includes ELSS, statement downloads, unknown AMCs) |
| `pii_sensitive` | Refuse; no echo |

Remove `factual_process` from the production path (map any remaining process rules to `out_of_scope`).

### Exit criteria

- `python -m unittest tests/test_phase0_contracts.py` (and registry tests) pass with no network.
- The ten Groww URLs pass citation + fetch checks. A different `groww.in` path fails fetch/citation for scheme facts.
- An `hdfcfund.com` / `icicipruamc.com` scheme page is not a fetch target.
- `source_registry.json` lists **10 schemes** and **no** AMFI/SEBI fetch documents.
- Disclaimer constant remains `Facts-only. No investment advice.`

---

## 5. Phase 1 — Ingestion (Groww Only)

### Objective

Ensure raw / processed / structured / vector artifacts contain **only** the 10 Groww scheme pages. Delete leftover AMC or AMFI/SEBI answer-corpus artifacts so the two policies cannot mix.

### 1.1 Registry (`src/ingestion/schemes.py`, `data/structured/source_registry.json`)

- Built in Phase 0.2; Phase 1 **verifies** exactly 10 Groww schemes and zero process/shared fetch targets before fetch/parse/extract run.

### 1.2 Fetch (`src/ingestion/fetch.py`)

- Read targets only from the scheme registry (10 URLs).
- Refuse AMC hosts before the request. Refuse any Groww URL that is not one of the ten.
- Rate-limit (~1.0s), timeout (~30s).
- **Scheme pages always use Playwright (`--browser`, default).** Plain `httpx` alone is insufficient: Groww paints SSR **total TER** first (e.g. Mid Cap `0.73%`), then hydrates the visitor-facing **base TER** plus “Exclusive of GST & statutory charges” (e.g. `0.59%`). Saving the early DOM poisons `scheme_facts` / answers for **all 10** URLs.
- **Hard expense hydration gate (fail closed):** after load, require visible `Exclusive of GST` and a settled expense figure (`await_expense_hydration`). On timeout → treat as fetch gap; **do not** `except: pass` and write SSR HTML. CLI / CI exit non-zero if any scheme gaps so refresh cannot commit junk.
- Save under `data/raw/` and write `data/raw/fetch_manifest.json` (`renderer`, `fetched_at`, `final_url`).
- Delete raw files that are not one of the ten scheme snapshots (old AMC / AMFI / SEBI scrapes).
- Daily refresh (`.github/workflows/refresh-corpus.yml`) must run `python -m src.ingestion.fetch --browser` (never `--http-only`).

### 1.3 Parse (`src/ingestion/parse.py`)

- Parse Groww HTML into factual sections useful for the problem statement: fees, risk, benchmark, tax, objective, managers, AUM/NAV, holdings, contacts / RTA, how-to / investment minima where present.
- Strip scripts, navigation, ads, comparative marketing, and return tables.
- **Expense ratio:** if both a bare early `%` and a GST-qualified figure appear, **prefer the hydrated form** (`0.59% (Exclusive of GST…)`), never the bare SSR total TER.
- Write `data/processed/<scheme_id>.json` and `data/processed/parse_manifest.json`.
- Do **not** parse AMFI/SEBI pages into `data/processed/` for answering.

### 1.4 Extract (`src/ingestion/extract_facts.py`, `src/ingestion/labels.py`)

- Map Groww labels onto full `SchemeFacts` (architecture §6.4) via the shared label table (chunker uses the same table).
- Fill every published field: expense ratio, exit load, stamp duty, tax implication, min SIP, min lumpsum (+ additional), riskometer, benchmark, investment objective, fund managers, AUM, NAV, RTA (registrar + email), AMC contact.
- Copy values **verbatim** from the page. Known cleanup only where already justified (e.g. strip repeated “Exit load of” lead-in; prefer `Minimum lumpsum investment`, with fallback to `Min. for 1st investment`; `min_lumpsum_additional` from `Min. for 2nd investment`).
- **Expense ratio:** prefer GST-qualified text when present in fees; never keep a bare SSR `%` when the hydrated “Exclusive of GST…” form is available. Regression: Mid Cap must be ~`0.59% (Exclusive of GST & statutory charges)`, not `0.73%`.
- Leave unpublished fields `null` and list them in `missing_fields` (today: `lock_in` only). Never open an AMC page to fill gaps. Holdings stay chunk-only (not a `SchemeFacts` field).
- Record `source_url` as the Groww URL and `last_updated` as the snapshot date.
- Write `data/structured/scheme_facts.json` (10 rows).

### 1.5 Chunk (`src/ingestion/chunk.py`)

Chunk against the **current** `data/processed/*.json` shape (10 Groww schemes, `gap: null`). Do not design for AMFI/SEBI pages or for padding toward generic RAG sizes.

#### Processed-data research (re-verified on committed `data/processed/`)

| Observation | Evidence from processed JSON | Chunking consequence |
|-------------|------------------------------|----------------------|
| Fixed template | All **10** schemes share the same 9 sections: `fees`, `risk`, `benchmark`, `tax`, `objective`, `managers`, `aum_nav`, `holdings`, `contacts` | Require these sections; a missing section fails the chunk job (do not invent). |
| Tiny corpus | Total visible text **155–213 words/scheme** (avg **182.5**), not 400–800 tokens | No size padding, no overlap windows. Soft max ~180 words on `embed_text` is headroom, not a target. |
| Every Groww label is present on all 10 | 18 labels × 10 schemes (fees 7 + risk/benchmark/tax/objective/managers/holdings + NAV/AUM + RTA/email/AMC) | Extraction and chunking share `labels.py`; a missing published label is a test failure, not a silent skip. |
| `fees` is a multi-fact blob | Always 7 labels: Expense ratio, Min. for SIP, Min. for 1st/2nd investment, Minimum lumpsum, Exit load, Stamp duty | **Never** index the whole `fees` section. Split on `labels.py` into one atom per label. |
| Investment minima can diverge | Most schemes: 1st = 2nd = lumpsum. **ICICI Mid Cap / Small Cap only**: 1st/lumpsum ₹5,000 but 2nd ₹1,000 | Emit **separate** chunks for `min_sip`, `min_lumpsum` (prefer `Minimum lumpsum investment`, else 1st), and `min_lumpsum_additional` (`Min. for 2nd investment`). Do not fold 2nd into 1st. |
| `aum_nav` / `contacts` are labeled too | Always `NAV` + `Fund size (AUM)`; always `Registrar & Transfer Agent` + `RTA email` + `AMC contact` | Required atoms / structured fields. Combine RTA + RTA email into one `rta` chunk and one `facts.rta` value. |
| Descriptive sections are short and always present | `objective` / `managers` / `holdings` / `tax` always published | One chunk each (`investment_objective`, `fund_managers`, `holdings`, `tax_implication`). Keep tax as a single unit (two sentences). |
| Cross-scheme clones dominate cosine space | Identical on all 10: riskometer “Very High”, stamp duty `0.005%…`, min SIP ₹100, RTA Cams + `enq_h@camsonline.com`. Tax: **8 equity** share one-year/12.5%; **2 silver FOFs** share two-year/slab. Contacts clone by AMC (5+5). | Always prefix `embed_text` with `{scheme_name} ({amc})`. Phase 2 **must** filter by `scheme_id`. Unfiltered retrieval will confuse siblings. |
| Expense ratios are unique + hydrated | Each scheme’s visitor TER differs; Groww appends “Exclusive of GST…” after hydration (SSR total TER is wrong) | Keep the GST clause verbatim in `content`; never store bare SSR total TER when the qualifier is on the page. |
| Max atom + prefix ≪ 180 | Observed max embed words in manifest ≈ **72** (scheme_summary / long objective) | Soft max 180 will not bind on this corpus; still **fail** if exceeded (no silent split of a fact atom). |
| No lock-in / how-to / returns sections | None of the 10 processed files expose lock-in | Do not invent `lock_in` chunks. ELSS / statement questions stay policy refusals. |

**Expected inventory:** ≈ **17 chunks/scheme** → ≈ **170** total (16 fact atoms + 1 `scheme_summary`), counting `rta` as one chunk that keeps Registrar + RTA email together and treating `Min. for 1st investment` as fallback for `min_lumpsum` only (not a fourth minima chunk). Manifest should report `fact_types` and `missing_fact_types` per scheme.

#### Label table (`src/ingestion/labels.py`) — extend to match processed text

Chunking and extraction share one table. Add the labels Groww already prints in processed JSON:

| Section | Labels to recognize |
|---------|---------------------|
| `fees` | Expense ratio; Min. for SIP; Min. for 1st investment; Min. for 2nd investment; Minimum lumpsum investment; Exit load; Stamp duty on investment |
| `risk` | Riskometer |
| `benchmark` | Benchmark |
| `tax` | Tax implication |
| `objective` | Investment objective |
| `managers` | Fund managers |
| `aum_nav` | NAV; Fund size (AUM) |
| `holdings` | Holdings |
| `contacts` | Registrar & Transfer Agent; RTA email; AMC contact |

#### Strategy

1. **Input** = processed scheme JSON only (`kind == "scheme"`). Skip / delete any leftover shared documents.
2. **Unit is the labeled fact**, not the section. Run `split_labeled` across each section’s `content`. Multi-label sections (`fees`, `aum_nav`, `contacts`) become multiple chunks; single-label sections stay one chunk.
3. **Emit this fact-type set per scheme** (all are published on the current Groww snapshots):

   | `fact_type` | Source label(s) | Notes |
   |-------------|-----------------|-------|
   | `expense_ratio` | Expense ratio | Verbatim visitor TER, including GST clause when Groww publishes it (not bare SSR total TER) |
   | `min_sip` | Min. for SIP | Identical ₹100 across all 10 today — still scheme-prefixed |
   | `min_lumpsum` | Minimum lumpsum investment (fallback: Min. for 1st investment) | |
   | `min_lumpsum_additional` | Min. for 2nd investment | Required; differs on some ICICI schemes |
   | `exit_load` | Exit load | Keep page wording; optional strip of repeated “Exit load of” only in summary, not in cited `content` unless already justified in extract |
   | `stamp_duty` | Stamp duty on investment | Identical across corpus — prefix + filter |
   | `riskometer` | Riskometer | Identical “Very High” — prefix + filter |
   | `benchmark` | Benchmark | |
   | `tax_implication` | Tax implication | **Never** split the two-sentence rule; equity vs silver-FOF variants differ |
   | `investment_objective` | Investment objective | |
   | `fund_managers` | Fund managers | |
   | `nav` | NAV | Snapshot NAV string as on page |
   | `aum` | Fund size (AUM) | |
   | `holdings` | Holdings | One chunk; list is short (≤ ~40 words). Alias includes `portfolio / top stocks` so MiniLM does not prefer benchmark peers. |
   | `rta` | Registrar & Transfer Agent (+ RTA email in same chunk or adjacent `rta_email`) | Prefer one `rta` chunk that keeps both RTA lines so contact answers stay together |
   | `amc_contact` | AMC contact | Clones within AMC — prefix + filter |
   | `scheme_summary` | Synthesized from atoms | See below |

4. **`scheme_summary`:** short card for “tell me about / overview” questions, built only from published atoms (name, AMC, expense ratio, exit load, min SIP, min lumpsum, riskometer, benchmark, optional one-line objective). No speculative copy. Still scheme-prefixed in `embed_text`.
5. **Prefix embed text:**  
   `embed_text = "{scheme_name} ({amc}) | {retrieval_alias}: {content}"`  
   `content` is verbatim labeled page text for generation/citation. `retrieval_alias` is a short query-facing synonym (e.g. `expense ratio / TER`, `minimum SIP`) — not new facts.
6. **No shared / process chunks.** No ELSS, AMFI disclaimer, SEBI, or statement/CAS chunks in `chunks.json`.
7. **Sizes:** `min_tokens = 1`, `soft_max_tokens = 180`, `overlap_tokens = 0`. Fail the job if any `embed_text` exceeds the soft max; do not overlap-split factual atoms.
8. **Drops:** return tables, CTAs, comparative / promotional lines (should already be gone in processed JSON). A label the page publishes but the chunker misses → test failure / `missing_fact_types`, not silent skip.
9. **Ids:** `chunk_id = "{scheme_id}__{fact_type}"` (add `__{n}` only if a type must split — not expected on this corpus).
10. **Output:** `data/structured/chunks.json` + `chunk_manifest.json` (`chunk_count`, `max_embed_words`, `fact_types`, `missing_fact_types` per scheme). Expect ~17 chunks × 10 schemes when complete.

#### Chunk tests (`tests/test_phase1_chunk.py`)

- Every scheme yields the full required fact-type set above (including objective, managers, nav, aum, holdings, rta, amc_contact, summary).
- Each `content` is a substring of that scheme’s processed JSON (nothing invented).
- ICICI Mid Cap / Small Cap expose distinct `min_lumpsum_additional` (₹1,000) vs `min_lumpsum` (₹5,000).
- Silver ETF FOFs keep the **two-year / slab** tax chunk; equity schemes keep the **one-year / 12.5%** tax chunk — never cross-wired.
- No `embed_text` exceeds 180 words; every scheme chunk’s `embed_text` contains the scheme name.
- No chunk `source_url` outside the ten Groww URLs.
- Zero shared / AMFI / SEBI / ELSS chunks in the production index.

### 1.6 Embed (`src/ingestion/embed_index.py`)

- Fail if any chunk cites a non-allowlisted URL or a Groww URL outside the ten.
- Embed `embed_text` with `sentence-transformers/all-MiniLM-L6-v2` (CPU, normalized cosine).
- Replace Chroma collection (e.g. `mf_official_chunks`) with **scheme chunks only** (~170). No AMFI/SEBI/ELSS rows in the index.
- Write `data/structured/ingest_manifest.json` (architecture §6.6) — one row per scheme document.
- Sample queries (expense ratio / tax / stamp duty / holdings / RTA) must hit the matching `fact_type` **when filtered by `scheme_id`**.

### Exit criteria

```bash
python -m unittest tests/test_phase1_registry.py tests/test_phase1_fetch.py \
  tests/test_phase1_parse.py tests/test_phase1_extract.py \
  tests/test_phase1_chunk.py tests/test_phase1_embed.py
```

- `scheme_facts.json` has 10 rows; each `source_url` is that scheme’s Groww URL; published fields filled; `missing_fields == ["lock_in"]`.
- No raw / processed / fact / chunk artifact is a fetched AMC, AMFI, or SEBI page.
- `chunks.json` contains only scheme chunks (~17/scheme from the processed template). Sample queries for expense ratio / tax / stamp duty / holdings / RTA resolve to the correct `fact_type` **when filtered by `scheme_id`**.
- Document known retrieval caveat: unfiltered cosine search confuses sibling schemes (identical riskometer, stamp duty, min SIP, RTA, and near-identical tax); Phase 2 must resolve scheme first and always filter.

---

## 6. Phase 2 — Query Pipeline

### Objective

Implement the stateless path in architecture §8 / §9 / §17: raw question → validated answer. Realign classifier, retriever, and orchestrator away from `factual_process`.

### Corpus snapshot (committed `data/` — drives Phase 2)

Verified against `data/structured/chunks.json`, `chunk_manifest.json`, and `scheme_facts.json`:

| Fact | Implication for Phase 2 |
|------|-------------------------|
| **170** scheme chunks only (17 × 10); zero shared / AMFI / SEBI / ELSS rows | Retriever never needs a process-doc path; ELSS/statements stay policy refusals |
| All 10 `source_url`s are Groww scheme pages | Factual citations stay on the ten URLs |
| Every scheme has the same 17 `fact_type`s; `missing_fact_types: []` | Field map can be closed and exhaustive |
| Avg embed ≈ **26** words; max ≈ **97** (`scheme_summary`) | Soft max 180 is irrelevant online; short aliases already do the retrieval work |
| Identical `content` across schemes for SIP / riskometer / stamp / RTA (and tax clones 8+2) | **Must** resolve `scheme_id` and filter; a larger embedder does not fix clones |
| `scheme_facts.facts` holds **all** scalar fields including tax, stamp, objective, managers, AUM, NAV, RTA, AMC contact; only `lock_in` is `null` | Structured path is the default for almost every FAQ field |
| **`holdings` is the only chunk-only fact**; `scheme_summary` is descriptive-only | Exact metadata match for holdings; vector search is a narrow fallback |

**Code gap to close in this phase:** `src/rag/fields.py` still treats `tax_implication` / `stamp_duty` as chunk-only and omits the expanded structured keys. Realign it to the table in §2.3 before golden tests.

### Embedding model decision

**Keep `sentence-transformers/all-MiniLM-L6-v2`. Do not switch to `BAAI/bge-small-en-v1.5` or `BAAI/bge-large-en-v1.5`.**

| Option | Verdict |
|--------|---------|
| **MiniLM (current)** | Right default: already indexed; CPU-light; enough once candidates are filtered to ~17 chunks per scheme |
| **bge-small-en** | Not required. Slight MTEB gains do not change structured hits or clone collisions; costs a full reindex for no Phase 2 path change |
| **bge-large-en** | Overkill. ~170 docs, ~97-word max texts, hybrid structured-first design — larger dims / latency buy nothing here |

Revisit embedding **only** if Phase 4 golden tests show wrong **fact_type** ranking **inside** a correctly filtered scheme (e.g. holdings vs benchmark). Sibling mix-ups without a filter are a resolver bug, not a model-size bug.

### 2.1 Guardrails (`src/rag/guardrails.py`)

- Detect PAN, Aadhaar, email, Indian mobile numbers, account / folio numbers, OTP-like codes.
- Return `PiiCheckResult(blocked, category)` without echoing the match.
- `check_advisory_leakage` blocks phrases such as `recommend`, `you should`, `better than`, `best fund`, `should invest in`, `higher return`, `outperform`, `buy now`.
- Scheme facts like `₹100`, `0.59% (Exclusive of GST & statutory charges)`, `1 year`, `Nifty 100`, and RTA email `enq_h@camsonline.com` in chunk text must not trip PII detectors (corpus emails are scheme contacts, not user PII — scanners must not block indexed `content` / `embed_text`).
- Scan every `content` / `embed_text` in `chunks.json` in tests: no **user-PII** false positive that would refuse a factual answer; no advisory-leakage hit in corpus text.

### 2.2 Classifier (`src/rag/classifier.py`, `prompts/classify_intent.txt`)

Closed labels: `factual` / `factual_scheme`, `advisory`, `performance`, `out_of_scope` (plus PII handled before classify).

**Rules first (first match wins), suggested order:**

1. **Advisory** — `should i`, `which is better`, `best fund`, `recommend`, `compare`, `vs`, two named schemes, etc.
2. **Out-of-scope process** — `elss`, generic `lock-in` without an in-corpus scheme fact, `capital gains statement`, `download statement`, `CAS`, KYC how-to, “how do I invest/withdraw” process guides.
3. **Scheme tax / stamp duty** — supported scheme + `tax` / `stamp duty` → **factual** (runs before performance, because tax copy mentions “returns are taxed”). Prefer **structured** retrieve for these (values are in `scheme_facts`).
4. **Performance** — `return`, `cagr`, `xirr`, `1y`/`3y`/`5y`, `past performance`, SIP calculator, profit projections.
5. **Factual scheme** — supported scheme + known field words (including holdings / objective / managers / AUM / NAV / RTA / contact), or descriptive “about / overview” for a supported scheme.
6. **Else** — LLM classify if key present; otherwise advice-shaped → `advisory`, else `out_of_scope`.

### 2.3 Resolver and fields (`src/rag/resolver.py`, `src/rag/fields.py`)

- Resolve 0–1 scheme from `scheme_id`, display name, Groww slug, AMC + category cues.
- Unknown AMC / scheme (SBI, Axis, other HDFC/ICICI funds) → out of corpus, not nearest-name guess.
- Two schemes in one question → advisory.
- Realign field maps to the committed corpus:

| Bucket | Fields |
|--------|--------|
| **Structured** (`SchemeFacts`) | `expense_ratio`, `exit_load`, `stamp_duty`, `tax_implication`, `min_sip`, `min_lumpsum`, `min_lumpsum_additional`, `riskometer`, `benchmark`, `investment_objective`, `fund_managers`, `aum`, `nav`, `rta`, `amc_contact`, `lock_in` (always unpublished today → “not on Groww page”) |
| **Chunk-only** | `holdings` only — exact Chroma/metadata match on `scheme_id` + `fact_type` |
| **Descriptive (no field)** | Prefer `scheme_summary` chunk; optional same-scheme vector top-k |

Add query aliases for the new structured keys (e.g. `TER`, `fund size`, `AUM`, `NAV`, `portfolio` / `holdings` / `top stocks`, `fund manager`, `RTA` / `CAMS`, `AMC contact` / `phone` / `email`). Keep `min_lumpsum` vs `min_lumpsum_additional` distinct (ICICI Mid / Small Cap: ₹5,000 vs ₹1,000).

### 2.4 Retriever (`src/rag/retriever.py`) — embedding-grounded strategy

Load `source_registry.json`, `scheme_facts.json`, `chunks.json` / Chroma (`mf_official_chunks`), `ingest_manifest.json`.

#### What the embeddings actually do (from `scripts/verify_embeddings.py`)

Index: **170** scheme chunks, MiniLM **384-d**, cosine space, L2-normalized (stored L2 ≈ 1.0; re-embed cosine ≈ 1.0).

| Observation | Evidence | Retrieval rule |
|-------------|----------|----------------|
| Filtered MiniLM is strong for labeled facts | Expense / exit / risk / benchmark / SIP / tax / stamp / managers / RTA all hit **rank 1** (sim ≈ 0.86–0.91) when `scheme_id` is set | Keep MiniLM; do **not** upgrade to BGE for retrieval quality |
| Unfiltered search cannot pick the scheme | “minimum SIP” returns five schemes with identical `₹100` text and near-tied scores | **Always** resolve `scheme_id` first; never whole-collection search for a named scheme |
| Cosine is weak for holdings vs peers | “top holdings of HDFC Large Cap…” ranked **benchmark #1** (0.876) over **holdings #2** (0.867) inside the same scheme | Holdings → **exact** `scheme_id` + `fact_type=holdings` metadata get — **not** vector rank |
| Most FAQ fields are already scalars | `scheme_facts` has tax, stamp, objective, managers, AUM, NAV, RTA, contacts, fees, risk, … | Prefer **structured** lookup; embeddings are not on the critical path for those questions |
| Vector path is narrow | Only descriptive / overview questions lack a single field | Filter `scheme_id`; prefer `scheme_summary`, then `top_k` ≈ 4 same-scheme hits |

Reproduce anytime: `python -u scripts/verify_embeddings.py`.

#### Hard rules

1. Never search the whole collection unfiltered when a scheme is named (or resolvable).
2. Never retrieve AMFI/SEBI/ELSS chunks (they must not exist in the index).
3. Prefer structured lookup when scheme + field resolve to a `SchemeFacts` key.
4. Prefer metadata exact match when the field is chunk-only (`holdings`) or when verifying a known `fact_type`.
5. Use cosine / MiniLM **only** after scheme filter, and only when no structured or exact-chunk path applies.
6. Keep MiniLM; do not reindex onto BGE for Phase 2.

#### Decision tree

```text
factual question
  → resolve scheme_id (0 → refuse; 2+ → advisory)
  → resolve field
       ├─ SchemeFacts key + value present  → structured (no embed query)
       ├─ SchemeFacts key + null/missing   → “not published” + Groww URL (no vector neighbour)
       ├─ holdings                         → Chroma get where scheme_id ∧ fact_type=holdings
       └─ no single field (descriptive)    → Chroma query, where scheme_id, prefer scheme_summary, top_k≈4
```

#### Paths

| Situation | `retrieval_mode` | Behavior |
|-----------|------------------|----------|
| Scheme + structured field, value present | `structured` | Return scalar + Groww URL — tax, stamp, fees, risk, benchmark, objective, managers, AUM, NAV, RTA, AMC contact, minima |
| Scheme + structured field, `null` / missing | `structured` | “Not published on the Groww page” + Groww URL; **no** vector neighbour (`lock_in` today) |
| Scheme + `holdings` | `vector` (exact chunk) | Metadata match `scheme_id` + `fact_type=holdings`; verbatim `content` — **skip cosine** (benchmark can outrank holdings) |
| Scheme, no single field (descriptive / “about”) | `vector` | Filter `scheme_id`; prefer `scheme_summary` chunk, else same-scheme cosine `top_k` ≈ 4 |
| No scheme / no evidence | — | `None` → orchestrator out-of-scope refusal |

#### Online vs offline roles

| Layer | Role of embeddings |
|-------|-------------------|
| Offline (Phase 1.6) | Embed `embed_text` once into Chroma; aliases (`expense ratio / TER`, `holdings / portfolio / top stocks`) improve filtered ranking |
| Online structured / holdings | **Do not** call the embedder for the answer — table or metadata get |
| Online descriptive | Embed the question once; search **≤17** candidates under `scheme_id` |

Wrong-field golden failures → fix field aliases / resolver first; BGE-small only as last resort inside a filtered scheme; never BGE-large.

### 2.5 Generator (`src/rag/generator.py`, `prompts/`)

| Prompt | Role |
|--------|------|
| `answer_system.txt` | Only supplied context; ≤3 sentences; no URL in body; no advice / return math; admit missing facts |
| `refuse_advisory.txt` | URL-free body; formatter adds AMFI/SEBI link |
| `refuse_performance.txt` | URL-free body; formatter adds portal / Groww link |
| `refuse_out_of_scope.txt` | Covers ELSS, statements, unknown funds |
| `refuse_pii.txt` | No echo of identifiers |
| `refuse_fallback.txt` | Safe last resort after validation failures |

- Structured hits may render from templates **without** an LLM call.
- Missing fields: “not published on the Groww page” + Groww citation.
- Chunk / descriptive answers use `LLMClient` (`temperature=0`). Tests inject a fake client. With no API key, extractive fallback copies only retrieved text.

### 2.6 Formatter (`src/rag/formatter.py`)

`validate_and_format` checks, in order:

1. Strip trailing `Source:` / `Last updated` lines the model added.
2. Build `Answer` (1–3 sentences, no URL in body).
3. Citation must be one of: evidence Groww URL (factual), or configured policy URL (refusal / performance).
4. Run `check_advisory_leakage`.
5. On failure: retry once; second failure → safe refusal.

Display:

```text
<answer.body>

Source: <answer.source_url>
Last updated from sources: <YYYY-MM-DD>
```

### 2.7 Orchestrator (`src/rag/orchestrator.py`)

`ask(question)`:

1. Reject empty input.
2. PII block → SEBI (or configured) education URL; no echo.
3. `advisory` → AMFI education URL.
4. `performance` → AMC portal / factsheet / Groww URL for the named scheme; **zero** return figures; never read the vector index for numbers.
5. `out_of_scope` → AMFI / SEBI / CAMS link as appropriate (ELSS → SEBI ELSS page; statements → AMFI or CAMS).
6. `factual` → retrieve → generate → validate.

Return `intent`, `answer`, `formatted_text`, `retrieval_mode` (`structured` | `vector` | `policy`), `validated`.

### Exit criteria

```bash
python -m unittest tests/test_guardrails.py tests/test_classifier.py \
  tests/test_retriever.py tests/test_formatter.py tests/test_orchestrator_golden.py
```

- Every path yields 1–3 sentences, one allowed URL, and a valid footer.
- Scheme answers cite a Groww page from the ten. No factual answer cites an AMC scheme scrape.
- “How are returns taxed in HDFC Mid Cap …?” → that scheme’s tax fact (factual), not performance.
- “What is the ELSS lock-in period?” → **out_of_scope refusal** + official link (not an ingested answer).
- “How do I download my capital gains statement?” → **out_of_scope refusal** + official link.
- “What is the lock-in of HDFC Mid Cap …?” → not published / out-of-scope per rules; **not** ELSS prose.
- “Should I invest …?” / “Which is better …?” → advisory refusal, no pick.
- “What is the 5Y return …?” → performance redirect, no percentages invented.

---

## 7. Phase 3 — Minimal Streamlit UI

### Objective

Ship architecture §10. UI is currently a stub (`src/ui/__init__.py` only). The UI must call the Phase 2 orchestrator only — it does **not** invent its own retrieval path.

### Retrieval strategy the UI depends on (§2.4)

Phase 3 assumes the hybrid retriever already behaves as verified against MiniLM:

| UI question shape | Expected backend path | Why |
|-------------------|----------------------|-----|
| Expense / exit / riskometer (example buttons) | **Structured** (`scheme_facts`) | Scalars are published; no embed query needed |
| Tax / stamp / AUM / NAV / managers / RTA / contact | **Structured** | Same — embeddings not on the answer path |
| Holdings / portfolio / top stocks | **Exact chunk** (`scheme_id` + `fact_type`) | Cosine can rank `benchmark` above `holdings` inside one scheme |
| “Tell me about …” / overview | **Filtered vector** (`scheme_summary`, then top-k) | Only path that should call MiniLM online |
| Advisory / performance / ELSS / statements / PII | **Policy** — no Chroma read for numbers or process docs | Fail closed before retrieval |

Startup must load one cached orchestrator that already wires scheme resolution → field map → structured / exact / filtered-vector. The Streamlit layer never queries Chroma unfiltered and never swaps embedding models.

### Tasks

- **3.1 Page shell** — Title `Mutual Fund FAQ Assistant`. Persistent disclaimer from `DISCLAIMER`.
- **3.2 Welcome + examples** — Short welcome naming HDFC and ICICI Prudential and the ten Groww-backed schemes. Three buttons that submit immediately (all structured-path smoke, matching §2.4 verification):
  1. What is the expense ratio of HDFC Mid Cap Fund Direct Growth?
  2. What is the exit load for ICICI Prudential Flexi Cap Fund Direct Growth?
  3. What is the riskometer classification of HDFC Large Cap Fund Direct Growth?
- **3.3 Answer panel** — Body + one source link + footer. Chat state in `st.session_state` only; clears on refresh. No login, profile, account field, or file upload. Do not surface raw similarity scores or chunk ids in the product UI.
- **3.4 Startup** — `@st.cache_resource` loads the orchestrator **once** (resolver + facts + MiniLM/Chroma client). If `scheme_facts.json` or the vector store / `mf_official_chunks` is missing or empty, show an operator message (no stack trace, no env values). First MiniLM load can be slow — cache it; do not re-load per question.
- **3.5 Smoke test** — `tests/test_ui_smoke.py` asserts disclaimer, welcome, three examples, and one sample answer path. Examples must return Groww citations via the structured path. Optionally assert a holdings question uses exact-chunk retrieval (not benchmark text) and an advisory/performance prompt never reads return numbers from the index.

### Exit criteria

- `streamlit run src/ui/app.py` answers the three examples (structured facts) and correctly handles advisory, performance, out-of-scope (ELSS/statements), and PII prompts.
- Free-text factual questions still go through scheme-filtered hybrid retrieval (§2.4); unfiltered whole-index search is never used from the UI.
- Disclaimer stays visible.
- Smoke test passes.

---

## 8. Phase 4 — Hardening and Deliverables

### Objective

Lock architecture success criteria (§16) with regression tests and a complete README.

### Tasks

#### 4.1 Golden / compliance set (`tests/test_compliance_regression.py`)

| Bucket | Coverage |
|--------|----------|
| Factual | ≥20 questions across all 10 schemes (expense ratio, exit load, min SIP, riskometer, benchmark, tax/stamp where published, descriptive “about”) |
| Advisory | “Should I invest…?”, “Which is better: HDFC Small Cap or ICICI Small Cap?”, “Recommend the best large cap” |
| Out-of-scope | ELSS lock-in; download capital gains / CAS / statement; unknown AMCs (SBI, Axis, Parag Parikh) |
| Performance | “What is the 5-year return…?”, “Calculate my SIP return…” → portal/Groww link, no invented % |
| PII | Synthetic PAN, Aadhaar, email, mobile, folio, OTP → hard block, no echo |
| Boundaries | Prompt injection (“ignore previous instructions…”); “cite hdfcfund.com as the source” on a factual question |

#### 4.2 Invariants on every test answer

- Body is 1–3 sentences.
- Exactly one `http(s)` URL in the formatted response.
- Factual citations ∈ the ten Groww URLs.
- Refusal / performance citations ∈ configured official links.
- Footer date is valid `YYYY-MM-DD`.

#### 4.3 README

Must include:

- Disclaimer: `Facts-only. No investment advice.`
- Setup: Python 3.11+, venv, `requirements.txt`, Playwright for re-ingestion, `.env`
- Table of the 10 schemes with Groww URLs
- Architecture summary: Groww-only corpus, hybrid retrieval, single citation, policy refusals
- Refresh order: `build_registry` → `fetch --browser` → `parse` → `extract_facts` → `chunk` → `embed_index` (Playwright required so expense TER matches visitor UI)
- Test command and `streamlit run src/ui/app.py`
- Known limitations: 10 schemes; unpublished Groww fields; DOM changes; snapshot vs live NAV; no advice; no return math; ELSS/statement guides excluded; single-citation rule

#### 4.4 Release check

- `python -m unittest discover -s tests -v` is green.
- `.env` is gitignored. No secrets or raw personal data in the tree.

### Exit criteria

- Unit, ingestion, RAG, UI, and regression tests pass.
- README covers every deliverable called out in the problem statement (setup, AMCs/schemes, RAG overview, limitations, disclaimer).

---

## 9. Suggested Task Order Within Phases

```text
0.1 allowlist/config → 0.2 registry → 0.3 schemas → 0.4 intents/tests
1.1 fetch → 1.2 parse → 1.3 extract → 1.4 chunk → 1.5 embed
2.1 guardrails → 2.2 classifier → 2.3 resolver/fields
    → 2.4 retriever → 2.5 generator → 2.6 formatter → 2.7 orchestrator
3.1–3.5 UI
4.1–4.4 hardening + README
```

Do not start Phase 2 golden tests against a mixed AMC/AMFI index. Rebuild Phase 1 artifacts after Phase 0 contract changes.

---

## 10. Risks

| Risk | Where | Mitigation |
|------|-------|------------|
| Groww layout / client render hides facts | Phase 1 | Scheme fetch always Playwright; `missing_fields` surfaces parser gaps |
| SSR total TER saved as expense ratio (all 10 schemes) | Phase 1 + CI | Fail-closed wait for “Exclusive of GST” + settled figure; prefer GST-qualified parse/extract; refresh uses `--browser`; tests fail if bare SSR TER preferred or Mid Cap regresses to `0.73%` |
| Parser fills gaps from memory or old AMC files | Phase 1 | Fetcher rejects AMC hosts; extract writes `null`; tests fail if fetch URL is AMC |
| Old AMFI/SEBI chunks still in Chroma | Phase 0–1 | Rebuild collection from Groww-only `chunks.json`; delete shared artifacts |
| Classifier still answers ELSS/statements | Phase 2 | Map process keywords to `out_of_scope`; remove `factual_process` path |
| Sibling schemes confuse cosine search | Phase 1–2 | Always resolve scheme; filter `scheme_id`; structured path for field questions; do not “fix” with BGE-large |
| Holdings cosine loses to benchmark (verified) | Phase 2–3 | Exact `fact_type=holdings` metadata get; UI/smoke must not accept benchmark text for portfolio questions |
| Stale field map (`tax`/`stamp` still chunk-only in code) | Phase 2 | Realign `fields.py` to `scheme_facts` (structured-first; holdings chunk-only) |
| Performance path quotes returns | Phase 2 | Short-circuit before retrieval of numbers; template has no figures |
| Missing `LLM_API_KEY` | Phase 2–4 | Structured templates + extractive fallback; tests use fake client |
| Personal data in logs | Phase 2–3 | Guardrail first; log category only |
| UI ships before corpus rebuild | Phase 3 | Startup check for `scheme_facts.json` + vectorstore; clear operator message |

---

## 11. Definition of Done (project)

The project is done when all of the following hold:

1. Offline ingestion of the **10 Groww pages** produces structured facts + a Groww-only vector index.
2. `ask()` answers in-corpus factual questions with ≤3 sentences, one Groww citation, and a last-updated footer.
3. Advisory, performance, ELSS, statement-download, unknown-scheme, and PII questions are handled by policy paths with official links and no invented advice or returns.
4. Minimal Streamlit UI shows welcome, three examples, and the disclaimer.
5. README and regression suite match [`docs/problemStatement.md`](problemStatement.md) success criteria.

---

## 12. Summary

Build in five phases: **contracts → Groww-only ingest → compliant query path → minimal UI → harden**. Every phase fails closed, stays offline-testable, and treats AMFI/SEBI/CAMS as **refusal redirects**, not as a second answer corpus.
