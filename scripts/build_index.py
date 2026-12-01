"""Build the Chroma index: Loading → Chunking → Embedding → Vector store.

Usage:
    python scripts/build_index.py            # incremental / refresh
    python scripts/build_index.py --rebuild  # wipe and rebuild
    python scripts/build_index.py --force-fetch
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.stages.chunker import chunk_corpus, validate_chunks  # noqa: E402
from app.stages.loader import load_corpus  # noqa: E402
from app.stages.vectorstore import collection_count, index_chunks  # noqa: E402


def banner(phase: int, name: str, detail: str) -> None:
    print(f"\n[Phase {phase}] {name} — {detail}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the GrowwChatbot vector index")
    parser.add_argument("--rebuild", action="store_true", help="delete and rebuild the collection")
    parser.add_argument("--force-fetch", action="store_true", help="re-fetch the five live pages")
    args = parser.parse_args()

    overall = time.perf_counter()

    banner(1, "Loading", "five allow-listed Groww pages")
    started = time.perf_counter()
    documents = load_corpus(force=args.force_fetch)
    print(f"  {len(documents)} pages in {time.perf_counter() - started:.2f}s")
    for document in documents:
        print(f"  · {document.key}: {document.fetch_mode}, {len(document.sections)} sections")

    banner(2, "Chunking", "hybrid facts + sections + managers")
    started = time.perf_counter()
    chunks = chunk_corpus(documents)
    problems = validate_chunks(chunks)
    print(f"  {len(chunks)} chunks in {time.perf_counter() - started:.2f}s")
    print(f"  validation: {'OK' if not problems else problems}")
    if problems:
        raise SystemExit(1)

    banner(3, "Embedding + Vector store", "all-MiniLM-L6-v2 → ChromaDB (cosine)")
    started = time.perf_counter()
    manifest = index_chunks(chunks, rebuild=args.rebuild)
    print(f"  indexed in {time.perf_counter() - started:.2f}s")
    print(f"  collection: {manifest['collection']} ({collection_count()} vectors)")
    print(f"  model: {manifest['embedding_model']} ({manifest['embedding_dim']}-d)")
    print(f"  manifest: data/index_manifest.json")

    print(f"\nDone in {time.perf_counter() - overall:.2f}s")
    print("Run the app:  .\\run.ps1 dev  →  http://localhost:8000")


if __name__ == "__main__":
    main()
