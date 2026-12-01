"""Phase 3b — Vector store (ChromaDB, cosine)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.config import SETTINGS
from app.models import Chunk
from app.stages.embedder import get_embedding_function

_CLIENT: Any | None = None
_COLLECTION: Any | None = None


def get_client() -> Any:
    global _CLIENT
    if _CLIENT is None:
        import chromadb

        SETTINGS.chroma_dir.mkdir(parents=True, exist_ok=True)
        _CLIENT = chromadb.PersistentClient(path=str(SETTINGS.chroma_dir))
    return _CLIENT


def get_collection(reset: bool = False) -> Any:
    global _COLLECTION
    if reset and _COLLECTION is not None:
        try:
            get_client().delete_collection(SETTINGS.collection_name)
        except Exception:  # noqa: BLE001 - collection may not exist
            pass
        _COLLECTION = None

    if _COLLECTION is None:
        client = get_client()
        embedding_function = get_embedding_function()
        try:
            collection = client.get_or_create_collection(
                name=SETTINGS.collection_name,
                embedding_function=embedding_function,
                configuration={"hnsw": {"space": "cosine"}},
            )
        except (TypeError, ValueError):
            # Older Chroma releases use metadata for the distance space.
            collection = client.get_or_create_collection(
                name=SETTINGS.collection_name,
                embedding_function=embedding_function,
                metadata={"hnsw:space": "cosine"},
            )
        _COLLECTION = collection
    return _COLLECTION


def reset_collection() -> None:
    global _COLLECTION
    try:
        get_client().delete_collection(SETTINGS.collection_name)
    except Exception:  # noqa: BLE001 - collection may not exist
        pass
    _COLLECTION = None


def collection_count() -> int:
    try:
        return int(get_collection().count())
    except Exception:  # noqa: BLE001
        return 0


def index_chunks(chunks: list[Chunk], rebuild: bool = False) -> dict[str, Any]:
    from app.stages.embedder import embed_texts

    if rebuild:
        reset_collection()

    collection = get_collection()
    if not chunks:
        return {"indexed": 0, "count": collection_count()}

    embeddings = embed_texts([chunk.text for chunk in chunks])
    batch_size = 64
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        collection.upsert(
            ids=[chunk.id for chunk in batch],
            documents=[chunk.text for chunk in batch],
            metadatas=[chunk.metadata for chunk in batch],
            embeddings=embeddings[start : start + batch_size],
        )

    manifest = {
        "collection": SETTINGS.collection_name,
        "embedding_model": SETTINGS.embedding_model,
        "embedding_dim": SETTINGS.embedding_dim,
        "chunk_count": collection_count(),
        "indexed_now": len(chunks),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": sorted({chunk.metadata["source_url"] for chunk in chunks}),
        "fetched_at": sorted({chunk.metadata["fetched_at"] for chunk in chunks}),
    }
    SETTINGS.manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def read_manifest() -> dict[str, Any]:
    if not SETTINGS.manifest_path.exists():
        return {}
    try:
        return json.loads(SETTINGS.manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def query(
    query_embedding: list[float],
    top_k: int = 5,
    where: dict[str, Any] | None = None,
) -> dict[str, Any]:
    collection = get_collection()
    kwargs: dict[str, Any] = {
        "query_embeddings": [query_embedding],
        "n_results": top_k,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        kwargs["where"] = where
    return collection.query(**kwargs)
