"""Phase 8 — HTTP API."""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.catalog import scheme_cards
from app.config import CORPUS, SETTINGS
from app.models import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    SchemeCard,
)
from app.pipeline import answer_question, ensure_index
from app.stages.vectorstore import collection_count, read_manifest

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=getattr(logging, SETTINGS.log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

EXAMPLE_QUESTIONS = [
    "What is the expense ratio of HDFC Large Cap Fund?",
    "What is the ELSS lock-in period?",
    "How do I download my capital gains statement?",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        ensure_index()
        logger.info("Vector index ready (%s chunks)", collection_count())
    except Exception as exc:  # noqa: BLE001 - surface via /api/health instead
        logger.warning("Index not ready at startup: %s", exc)
    yield


app = FastAPI(
    title="Groww Facts — HDFC Mutual Fund FAQ Assistant",
    description=(
        "Facts-only RAG assistant for five official Groww pages. "
        "No advice, no performance claims, no PII."
    ),
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    count = collection_count()
    manifest = read_manifest()
    return HealthResponse(
        status="ok",
        version=__version__,
        index_present=count > 0,
        chunk_count=count,
        embedding_model=SETTINGS.embedding_model,
        embedding_dim=SETTINGS.embedding_dim,
        llm_configured=bool(SETTINGS.groq_api_key),
        llm_model=SETTINGS.groq_model,
        corpus_pages=len(CORPUS),
        built_at=manifest.get("built_at"),
    )


@app.get("/api/schemes", response_model=list[SchemeCard])
def schemes() -> list[SchemeCard]:
    return [SchemeCard(**card) for card in scheme_cards()]


@app.get("/api/example-questions")
def example_questions() -> dict[str, list[str]]:
    return {"questions": EXAMPLE_QUESTIONS}


@app.post("/api/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message must not be blank")
    if len(message) > SETTINGS.max_message_chars:
        raise HTTPException(
            status_code=422,
            detail=f"Message is too long (max {SETTINGS.max_message_chars} characters)",
        )
    started = time.perf_counter()
    response = answer_question(message)
    response.pipeline["total_ms"] = int((time.perf_counter() - started) * 1000)
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Something went wrong while answering. Please retry.",
        },
    )


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
