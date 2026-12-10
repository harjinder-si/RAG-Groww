# Problem Statement: Mutual Fund FAQ Assistant (Facts-Only Q&A)

This document is the project context for the facts-only mutual fund FAQ assistant. It is derived from `docs/problemstatement.txt` and captures the full scope, constraints, and success criteria for the work.

Related docs: `docs/architecture.md`, `docs/implementation-plan.md`.

---

## Overview

Build a **facts-only Retrieval-Augmented Generation (RAG) FAQ assistant** for mutual fund schemes, using Groww’s public scheme pages as the primary data source.

The assistant answers objective, verifiable queries about **10 selected schemes** across **HDFC Mutual Fund** and **ICICI Prudential Mutual Fund** by retrieving information from indexed Groww URLs. Those pages aggregate data from official AMC, AMFI, and SEBI disclosures.

The system must **strictly avoid** investment advice, opinions, or recommendations. Every response must include a **single, clear source link** and follow defined rules for clarity, accuracy, and compliance.

---

## Objective

Design and implement a lightweight RAG-based assistant that:

- Answers factual queries about selected mutual fund schemes
- Uses a curated corpus of **10 indexed Groww scheme pages**
- Provides concise, source-backed responses

---

## Target Users

- Retail investors checking factual details of mutual fund schemes
- Customer support and content teams handling repetitive mutual fund queries

---

## Scope of Work

### 1. Corpus Definition

**Selected AMCs:** HDFC Mutual Fund and ICICI Prudential Mutual Fund (**5 schemes each**).

#### HDFC Mutual Fund

| Category | Groww URL |
|----------|-----------|
| Mid Cap | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| Small Cap | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| Large Cap | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| Commodities / Silver ETF FoF | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| Multi Cap | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

#### ICICI Prudential Mutual Fund

| Category | Groww URL |
|----------|-----------|
| Small Cap | https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth |
| Large Cap | https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth |
| Commodities / Silver ETF FoF | https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth |
| Mid Cap | https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth |
| Flexi Cap | https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth |

---

### 2. FAQ Assistant Requirements

The assistant must answer **facts-only** queries covered in the corpus, including:

- Expense ratio of a scheme
- Exit load details, stamp duty, and capital gains tax rules
- Minimum SIP and lumpsum (1st and 2nd) investment amounts
- Riskometer classification
- Benchmark index and investment objective
- Fund manager details, scheme AUM, NAV, and portfolio holdings
- Registrar & Transfer Agent (RTA) and AMC contact details (e.g., CAMS)

Every factual response must:

- Be limited to a **maximum of 3 sentences**
- Include **exactly one citation link** (the corresponding Groww scheme URL)
- Include the footer: `Last updated from sources: <date>`

**Factual response shape:**

```text
<1–3 factual sentences>

Source: <Groww scheme URL>
Last updated from sources: <date>
```

---

### 3. Refusal & Out-of-Scope Handling

The assistant must refuse non-factual, advisory, or out-of-corpus queries.

| Example query | Why it is refused |
|---------------|-------------------|
| “Should I invest in this fund?” | Advisory |
| “Which fund is better between HDFC and ICICI?” | Subjective comparison / advisory |
| “What is the ELSS lock-in period?” | Out of scope — not present in the 10 indexed scheme pages |
| “How do I download my capital gains statement?” | Out of scope — not present in the 10 indexed scheme pages |

Refusal responses should:

- Be polite and clearly worded
- Reinforce the facts-only and corpus-scope limitations
- Provide a relevant official link (e.g., AMFI, SEBI, or CAMS resource)

**Refusal response shape:**

```text
I can only share factual information from the indexed scheme pages, not investment advice or topics outside that corpus.
For official guidance, see: <AMFI / SEBI / CAMS link>
Last updated from sources: <date>
```

---

### 4. User Interface (Minimal)

The solution should include a simple interface with:

- A welcome message
- Three example questions
- A visible disclaimer: `Facts-only. No investment advice.`

---

## Constraints

### Data and Sources

- Retrieve answers **strictly** from the 10 indexed Groww scheme URLs
- Do **not** pull data from external blogs, forums, or unindexed web pages

### Privacy and Security

Do **not** collect, store, or process:

- PAN or Aadhaar numbers
- Account numbers
- OTPs
- Email addresses or phone numbers

### Content Restrictions

- No investment advice or recommendations
- No subjective performance comparisons or return projections
- For performance-related queries, direct users to the official AMC portal (`https://www.hdfcfund.com` or `https://www.icicipruamc.com`) or the scheme’s Groww page **without** making recommendations

### Transparency

- Responses must be short, factual, and verifiable
- Every answer must include a single source link and last-updated date

---

## Expected Deliverables

### README Document

Must include:

- Setup instructions
- Selected AMCs and 10 schemes
- Architecture overview (RAG approach)
- Known limitations, for example:
  - Static snapshot dependency
  - Single-citation rule for multi-scheme queries
  - Exclusion of ELSS / statement download guides

### Disclaimer Snippet

```text
Facts-only. No investment advice.
```

---

## Success Criteria

- Accurate retrieval of factual mutual fund information from the 10 indexed URLs
- Strict adherence to facts-only responses
- Consistent inclusion of valid source citations
- Proper refusal of advisory and out-of-scope queries
- Clean, minimal, and user-friendly interface

---

## Known Limitations (from brief)

- Corpus is limited to the **10 Groww scheme pages** listed above
- Answers depend on a **static ingestion snapshot**, not live market ticks
- **Single citation** per answer; multi-scheme questions cannot cite multiple URLs at once
- **ELSS lock-in** and **capital gains / statement download** guides are out of corpus and must be refused (with an official link where appropriate)
- No investment advice, rankings, or return projections

---

## Summary

The goal is to build a trustworthy, transparent, and compliant mutual fund FAQ assistant that prioritizes **factual accuracy over speculation**. Users receive verified, source-backed scheme details from the 10 indexed Groww pages, without advisory bias.
