"""FastAPI surface for Railway (and local) deploys.

Wraps the Phase 2 orchestrator only — no separate retrieval path.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.common.kb import (
    OPERATOR_MESSAGE,
    indexed_chunk_count,
    indexed_scheme_count,
    knowledge_base_status,
)
from src.rag.orchestrator import Orchestrator

MAX_QUESTION_CHARS = 1000

app = FastAPI(
    title="Mutual Fund FAQ Assistant API",
    version="0.1.0",
    description="Facts-only RAG over 10 Groww scheme pages (HDFC + ICICI Prudential).",
)


def _cors_origins() -> list[str]:
    raw = os.environ.get("CORS_ORIGINS", "").strip()
    if not raw:
        # Local Next.js / Vite defaults when CORS_ORIGINS is unset.
        return [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)


class AskResponse(BaseModel):
    intent: str
    retrieval_mode: str
    validated: bool
    body: str
    source_url: str
    last_updated: str
    formatted_text: str


class HealthResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    ready: bool
    schemes: int
    chunks: int
    detail: str | None = None


@lru_cache(maxsize=1)
def get_orchestrator() -> Orchestrator:
    """Load resolver + facts + MiniLM/Chroma once per process."""
    return Orchestrator()


def require_knowledge_base() -> None:
    message = knowledge_base_status()
    if message is not None:
        raise HTTPException(status_code=503, detail=message)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    schemes = indexed_scheme_count()
    chunks = indexed_chunk_count()
    message = knowledge_base_status()
    if message is not None:
        return ReadyResponse(ready=False, schemes=schemes, chunks=chunks, detail=message)
    return ReadyResponse(ready=True, schemes=schemes, chunks=chunks, detail=None)


@app.post("/api/ask", response_model=AskResponse)
def ask(
    payload: AskRequest,
    _: Annotated[None, Depends(require_knowledge_base)],
    orchestrator: Annotated[Orchestrator, Depends(get_orchestrator)],
) -> AskResponse:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is empty")
    try:
        result = orchestrator.ask(question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AskResponse(
        intent=result.intent,
        retrieval_mode=result.retrieval_mode,
        validated=result.validated,
        body=result.answer.body,
        source_url=str(result.answer.source_url),
        last_updated=result.answer.last_updated.isoformat(),
        formatted_text=result.formatted_text,
    )


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": "mutual-fund-faq-assistant",
        "docs": "/docs",
        "health": "/health",
        "ready": "/ready",
        "ask": "POST /api/ask",
        "disclaimer": "Facts-only. No investment advice.",
        "operator_hint": OPERATOR_MESSAGE,
    }
