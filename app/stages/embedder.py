"""Phase 3a — Embedding.

Uses the required ``all-MiniLM-L6-v2`` model. Chroma's ONNX implementation
ships the same weights and avoids a ~2 GB PyTorch dependency, which keeps the
demo portable and Vercel/Render friendly.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from app.config import SETTINGS

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")


@lru_cache(maxsize=1)
def get_embedding_function() -> Any:
    """Return a cached all-MiniLM-L6-v2 embedding function."""
    from chromadb.utils import embedding_functions

    SETTINGS.models_dir.mkdir(parents=True, exist_ok=True)
    try:
        return embedding_functions.ONNXMiniLM_L6_V2()
    except Exception:  # noqa: BLE001 - fallback across Chroma versions
        return embedding_functions.DefaultEmbeddingFunction()


def _encode(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    embedder = get_embedding_function()
    # Chroma's embedding functions accept ``input=`` in 0.5/1.x.
    vectors = embedder(input=texts)
    return [list(map(float, vector)) for vector in vectors]


def embed_texts(texts: list[str], batch_size: int = 64) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(_encode(texts[start : start + batch_size]))
    return vectors


def embed_query(text: str) -> list[float]:
    vectors = _encode([text])
    return vectors[0] if vectors else []


def model_info() -> dict[str, Any]:
    return {
        "model": SETTINGS.embedding_model,
        "dim": SETTINGS.embedding_dim,
        "provider": "chromadb ONNXMiniLM_L6_V2",
        "cache_dir": str(SETTINGS.models_dir),
    }
