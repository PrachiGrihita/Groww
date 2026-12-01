"""Phase 5 — Retrieval.

Typo/case-tolerant query understanding + Chroma similarity search.

Deterministic boosts keep numeric questions anchored to the structured fact
card, and manager questions anchored to the all-managers chunk.
"""

from __future__ import annotations

from typing import Any

from app.catalog import (
    build_search_query,
    detect_intent,
    detect_scheme,
    normalize,
)
from app.config import CORPUS, CORPUS_BY_KEY, SETTINGS
from app.models import RetrievalResult, RetrievedChunk
from app.stages.embedder import embed_query
from app.stages.vectorstore import query as vector_query

NUMERIC_INTENTS = {"expense_ratio", "exit_load", "min_sip", "min_lumpsum", "lock_in", "aum", "nav", "benchmark", "risk", "launch"}


def _source_for(scheme_key: str | None, intent: str) -> tuple[str, str]:
    if intent == "statement" or not scheme_key:
        page = CORPUS_BY_KEY["amc"]
        return page.url, page.short_name
    page = CORPUS_BY_KEY.get(scheme_key) or CORPUS_BY_KEY["amc"]
    return page.url, page.short_name


def _flatten(raw: dict[str, Any]) -> list[RetrievedChunk]:
    documents = (raw.get("documents") or [[]])[0]
    metadatas = (raw.get("metadatas") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]
    ids = (raw.get("ids") or [[]])[0]

    results: list[RetrievedChunk] = []
    for chunk_id, text, metadata, distance in zip(ids, documents, metadatas, distances):
        distance = float(distance)
        results.append(
            RetrievedChunk(
                id=str(chunk_id),
                text=text or "",
                metadata=dict(metadata or {}),
                distance=distance,
                score=max(0.0, 1.0 - distance),
            )
        )
    return results


def _boost(chunk: RetrievedChunk, intent: str) -> float:
    """Return a distance adjustment (negative = more relevant)."""
    chunk_type = chunk.metadata.get("chunk_type")
    boost = 0.0
    if intent in NUMERIC_INTENTS and chunk_type == "facts":
        boost -= 0.10
    if intent == "manager" and chunk_type == "manager":
        boost -= 0.12
    if intent == "statement" and chunk_type == "process":
        boost -= 0.15
    if intent == "amc_overview" and chunk_type in {"amc_facts", "amc_list"}:
        boost -= 0.10
    if intent == "objective" and chunk.metadata.get("section", "").lower().startswith("investment objective"):
        boost -= 0.05
    return boost


def _dedupe(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    seen: set[str] = set()
    unique: list[RetrievedChunk] = []
    for chunk in chunks:
        fingerprint = " ".join(chunk.text.lower().split())[:240]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(chunk)
    return unique


def retrieve(question: str, top_k: int | None = None) -> RetrievalResult:
    top_k = top_k or SETTINGS.top_k
    norm = normalize(question)
    scheme_match = detect_scheme(question)
    intent_match = detect_intent(question)
    search_query = build_search_query(question, scheme_match.key, intent_match.intent)
    source_url, source_title = _source_for(scheme_match.key, intent_match.intent)

    if not norm:
        return RetrievalResult(
            scheme_key=None,
            scheme_name=None,
            scheme_score=0.0,
            intent="general",
            intent_score=0.0,
            chunks=[],
            confidence=0.0,
            query=search_query,
            source_url=source_url,
            source_title=source_title,
        )

    vector = embed_query(search_query)
    where = {"scheme_key": scheme_match.key} if scheme_match.key else None
    raw = vector_query(vector, top_k=max(top_k * 3, 12), where=where)
    chunks = _flatten(raw)

    # If metadata filtering leaves nothing useful, retry globally.
    if not chunks and where:
        raw = vector_query(vector, top_k=max(top_k * 3, 12), where=None)
        chunks = _flatten(raw)

    candidates = [chunk for chunk in chunks if chunk.distance <= SETTINGS.max_distance]
    if not candidates:
        candidates = chunks[:top_k]

    for chunk in candidates:
        chunk.distance += _boost(chunk, intent_match.intent)

    candidates.sort(key=lambda item: item.distance)
    candidates = _dedupe(candidates)[:top_k]

    best_distance = candidates[0].distance if candidates else 1.0
    confidence = max(0.0, min(1.0, 1.0 - best_distance))

    confidence *= min(1.0, 0.6 + 0.4 * scheme_match.score) if scheme_match.key else 0.7
    confidence *= min(1.0, 0.65 + 0.35 * (intent_match.score / 1.5))

    return RetrievalResult(
        scheme_key=scheme_match.key,
        scheme_name=scheme_match.name,
        scheme_score=scheme_match.score,
        intent=intent_match.intent,
        intent_score=intent_match.score,
        chunks=candidates,
        confidence=round(confidence, 4),
        query=search_query,
        source_url=source_url,
        source_title=source_title,
        candidates=scheme_match.candidates,
    )


def debug_retrieval(question: str) -> dict[str, Any]:
    result = retrieve(question)
    return {
        "query": result.query,
        "scheme_key": result.scheme_key,
        "scheme_score": result.scheme_score,
        "intent": result.intent,
        "confidence": result.confidence,
        "chunks": [
            {
                "id": chunk.id,
                "distance": round(chunk.distance, 4),
                "type": chunk.metadata.get("chunk_type"),
                "section": chunk.metadata.get("section"),
                "preview": chunk.text[:160],
            }
            for chunk in result.chunks
        ],
    }
