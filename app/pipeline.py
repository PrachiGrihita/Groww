"""Phase 4 — Pipeline orchestration.

Composes every stage and returns a trace so the demo can show exactly what
happened: loading → chunking → embedding → retrieval → guards → answer.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from app.catalog import detect_intent, detect_scheme
from app.config import CORPUS, SETTINGS
from app.models import ChatResponse
from app.stages import guards as guard_stage
from app.stages.answer import generate_answer
from app.stages.chunker import chunk_corpus, validate_chunks
from app.stages.loader import load_corpus
from app.stages.retriever import retrieve
from app.stages.vectorstore import (
    collection_count,
    index_chunks,
    read_manifest,
)

logger = logging.getLogger(__name__)

_LAST_INDEX_STATS: dict[str, Any] = {}


def ensure_index(force: bool = False) -> dict[str, Any]:
    """Build the Chroma index from the committed snapshots if it is missing."""
    global _LAST_INDEX_STATS
    if force:
        _LAST_INDEX_STATS = {}

    count = collection_count()
    if count > 0 and not force:
        manifest = read_manifest()
        return {
            "pages": len(CORPUS),
            "chunks": count,
            "cached": True,
            "built_at": manifest.get("built_at"),
            "loading_ms": 0,
            "chunking_ms": 0,
            "embedding_ms": 0,
        }

    started = time.perf_counter()
    documents = load_corpus()
    loading_ms = int((time.perf_counter() - started) * 1000)

    started = time.perf_counter()
    chunks = chunk_corpus(documents)
    chunking_ms = int((time.perf_counter() - started) * 1000)
    problems = validate_chunks(chunks)
    if problems:
        logger.warning("Chunk validation problems: %s", problems)

    started = time.perf_counter()
    index_chunks(chunks, rebuild=force)
    embedding_ms = int((time.perf_counter() - started) * 1000)

    stats = {
        "pages": len(documents),
        "chunks": len(chunks),
        "cached": False,
        "loading_ms": loading_ms,
        "chunking_ms": chunking_ms,
        "embedding_ms": embedding_ms,
        "fetch_modes": sorted({document.fetch_mode for document in documents}),
    }
    _LAST_INDEX_STATS = stats
    return stats


def _index_trace(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        "loading": {
            "pages": stats.get("pages", len(CORPUS)),
            "mode": ",".join(stats.get("fetch_modes", [])) or ("cached" if stats.get("cached") else "snapshot"),
            "ms": stats.get("loading_ms", 0),
            "cached": stats.get("cached", True),
        },
        "chunking": {
            "strategy": "hybrid facts + section-aware + overlap",
            "chunks": stats.get("chunks", 0),
            "ms": stats.get("chunking_ms", 0),
        },
        "embedding": {
            "model": SETTINGS.embedding_model,
            "dim": SETTINGS.embedding_dim,
            "vector_db": "ChromaDB",
            "ms": stats.get("embedding_ms", 0),
        },
    }


def answer_question(message: str, request_id: str | None = None) -> ChatResponse:
    request_id = request_id or uuid.uuid4().hex[:12]
    total_start = time.perf_counter()

    # Greetings don't need retrieval.
    if guard_stage.is_greeting(message):
        index_stats = ensure_index()
        answer = guard_stage.greeting_answer()
        amc = guard_stage.CORPUS_BY_KEY["amc"]
        trace = _index_trace(index_stats)
        trace.update(
            {
                "retrieval": {"skipped": True, "reason": "greeting", "ms": 0},
                "guards": {"passed": True, "flags": [], "ms": 0},
                "answer": {
                    "llm_used": False,
                    "ms": int((time.perf_counter() - total_start) * 1000),
                },
                "total_ms": int((time.perf_counter() - total_start) * 1000),
            }
        )
        return ChatResponse(
            answer=answer,
            source_url=amc.url,
            source_title=amc.short_name,
            last_updated="See source page",
            request_id=request_id,
            pipeline=trace,
        )

    # Pre-retrieval guards: PII, advice, performance, obvious scope misses.
    guard_start = time.perf_counter()
    pre_guard = guard_stage.run_guards(message, retrieval=None)
    if pre_guard.blocked and pre_guard.guard_type != "scope":
        index_stats = ensure_index()
        trace = _index_trace(index_stats)
        trace.update(
            {
                "retrieval": {"skipped": True, "reason": "guard", "ms": 0},
                "guards": {
                    "passed": False,
                    "flags": pre_guard.flags,
                    "ms": int((time.perf_counter() - guard_start) * 1000),
                },
                "answer": {
                    "llm_used": False,
                    "ms": int((time.perf_counter() - total_start) * 1000),
                },
                "total_ms": int((time.perf_counter() - total_start) * 1000),
            }
        )
        return ChatResponse(
            answer=pre_guard.message,
            source_url=pre_guard.source_url,
            source_title=pre_guard.source_title,
            last_updated=_today_label(),
            refused=True,
            refusal_type=pre_guard.guard_type,  # type: ignore[arg-type]
            request_id=request_id,
            pipeline=trace,
        )

    index_stats = ensure_index()

    retrieval_start = time.perf_counter()
    retrieval = retrieve(message, top_k=SETTINGS.top_k)
    retrieval_ms = int((time.perf_counter() - retrieval_start) * 1000)

    guard_start = time.perf_counter()
    post_guard = guard_stage.run_guards(message, retrieval=retrieval)
    guards_ms = int((time.perf_counter() - guard_start) * 1000)
    if post_guard.blocked:
        trace = _index_trace(index_stats)
        trace.update(
            {
                "retrieval": {
                    "scheme": retrieval.scheme_key,
                    "intent": retrieval.intent,
                    "confidence": retrieval.confidence,
                    "top_k": len(retrieval.chunks),
                    "ms": retrieval_ms,
                },
                "guards": {"passed": False, "flags": post_guard.flags, "ms": guards_ms},
                "answer": {
                    "llm_used": False,
                    "ms": int((time.perf_counter() - total_start) * 1000),
                },
                "total_ms": int((time.perf_counter() - total_start) * 1000),
            }
        )
        return ChatResponse(
            answer=post_guard.message,
            source_url=post_guard.source_url,
            source_title=post_guard.source_title,
            last_updated=_today_label(),
            refused=True,
            refusal_type=post_guard.guard_type,  # type: ignore[arg-type]
            request_id=request_id,
            pipeline=trace,
        )

    answer_start = time.perf_counter()
    answer = generate_answer(message, retrieval)
    answer_ms = int((time.perf_counter() - answer_start) * 1000)

    trace = _index_trace(index_stats)
    trace.update(
        {
            "retrieval": {
                "scheme": retrieval.scheme_key,
                "scheme_matched": retrieval.scheme_name,
                "scheme_score": round(retrieval.scheme_score, 3),
                "intent": retrieval.intent,
                "intent_score": round(retrieval.intent_score, 3),
                "confidence": retrieval.confidence,
                "top_k": len(retrieval.chunks),
                "chunks": [
                    {
                        "id": chunk.id,
                        "type": chunk.metadata.get("chunk_type"),
                        "section": chunk.metadata.get("section"),
                        "distance": round(chunk.distance, 4),
                    }
                    for chunk in retrieval.chunks
                ],
                "ms": retrieval_ms,
            },
            "guards": {"passed": True, "flags": [], "ms": guards_ms},
            "answer": {"llm_used": answer.llm_used, "ms": answer_ms},
            "total_ms": int((time.perf_counter() - total_start) * 1000),
        }
    )

    return ChatResponse(
        answer=answer.answer,
        source_url=answer.source_url,
        source_title=answer.source_title,
        last_updated=answer.last_updated,
        refused=False,
        refusal_type=None,
        llm_used=answer.llm_used,
        request_id=request_id,
        pipeline=trace,
    )


def _today_label() -> str:
    from datetime import date

    return date.today().strftime("%d %b %Y")


def debug(message: str) -> dict[str, Any]:
    retrieval = retrieve(message)
    intent = detect_intent(message)
    scheme = detect_scheme(message)
    return {
        "message": message,
        "scheme": {"key": scheme.key, "name": scheme.name, "score": scheme.score, "candidates": scheme.candidates},
        "intent": {"key": intent.intent, "label": intent.label, "score": intent.score},
        "retrieval": {
            "query": retrieval.query,
            "confidence": retrieval.confidence,
            "source": retrieval.source_url,
            "chunks": [
                {
                    "id": chunk.id,
                    "distance": round(chunk.distance, 4),
                    "type": chunk.metadata.get("chunk_type"),
                    "preview": chunk.text[:180],
                }
                for chunk in retrieval.chunks
            ],
        },
    }


def main() -> None:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Ask the Groww facts assistant")
    parser.add_argument("question", nargs="?", help="question text")
    parser.add_argument("--debug", action="store_true", help="show retrieval details")
    args = parser.parse_args()

    question = args.question or input("Ask a factual question: ").strip()
    if args.debug:
        print(json.dumps(debug(question), indent=2, ensure_ascii=False))
    response = answer_question(question)
    print(f"\n{response.answer}")
    print(f"\nSource: {response.source_title} — {response.source_url}")
    print(f"Last updated from sources: {response.last_updated}")
    if response.refused:
        print(f"Refused: {response.refusal_type}")
    print(f"LLM used: {response.llm_used}")


if __name__ == "__main__":
    main()
