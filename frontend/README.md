# Mutual Fund FAQ Assistant — Frontend

Next.js (App Router) UI for Vercel. Talks **only** to the Railway FastAPI backend — no Python RAG and no `LLM_API_KEY` in this package.

## Local development

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

| Variable | Purpose |
|----------|---------|
| `NEXT_PUBLIC_API_BASE_URL` | Railway (or local) API origin, no trailing slash |

Default in `.env.example` points at the production Railway service. For a local API:

```bash
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

## Deploy on Vercel

1. Import the monorepo on Vercel.
2. Set **Root Directory** to `frontend`.
3. Framework preset: **Next.js**.
4. Add env:
   ```text
   NEXT_PUBLIC_API_BASE_URL=https://thriving-fulfillment-production-3a3173db.up.railway.app
   ```
5. Deploy. Copy the production URL (e.g. `https://<project>.vercel.app`).
6. On Railway, set:
   ```text
   CORS_ORIGINS=https://<vercel-domain>,http://localhost:3000
   ```
7. Redeploy or restart the Railway service so CORS picks up the new origin.
8. Smoke-test Ask from the live Vercel site (browser network tab should show calls only to Railway `/api/ask`).

Never set `LLM_API_KEY` / `GROQ_API_KEY` on Vercel.

## Product surface

- Title: Mutual Fund FAQ Assistant  
- Disclaimer: Facts-only. No investment advice.  
- Three example questions, ephemeral chat, one Source URL, last-updated footer  
- Operator panel when `GET /ready` reports not ready  
