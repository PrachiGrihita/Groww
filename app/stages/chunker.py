"""Phase 2 — Chunking.

Hybrid strategy:

1. Structured fact card per scheme (precision for numeric questions).
2. Manager card listing *every* current manager (change request 20.1).
3. Section-aware chunks from the visible page text, sentence-packed with
   overlap (recall for narrative questions).
4. Curated process chunk for statement downloads.
5. AMC overview + scheme-list chunks.

Every chunk carries full provenance metadata.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable

from app.config import ALLOWED_URLS, SCHEME_PAGES
from app.models import Chunk, SchemeDocument, Section

MAX_CHARS = 1100
MIN_CHARS = 60
OVERLAP_CHARS = 120


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _split_sentences(text: str) -> list[str]:
    text = _clean(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9₹])", text)
    return [part.strip() for part in parts if part.strip()]


def _pack_sentences(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    sentences = _split_sentences(text)
    if not sentences:
        return []
    if sum(len(sentence) for sentence in sentences) <= max_chars:
        return [_clean(" ".join(sentences))]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for sentence in sentences:
        if current and current_len + len(sentence) + 1 > max_chars:
            chunks.append(_clean(" ".join(current)))
            # Carry the last sentence as overlap context.
            tail = current[-1] if len(current[-1]) <= overlap else ""
            current = [tail] if tail else []
            current_len = len(tail)
        current.append(sentence)
        current_len += len(sentence) + 1

    if current:
        chunks.append(_clean(" ".join(current)))
    return [chunk for chunk in chunks if chunk]


def _metadata(document: SchemeDocument, section: str, chunk_type: str) -> dict[str, Any]:
    return {
        "scheme": document.scheme,
        "scheme_key": document.key,
        "section": section,
        "chunk_type": chunk_type,
        "source_url": document.source_url,
        "source_title": document.source_title,
        "fetched_at": document.fetched_at,
        "legacy_url": document.legacy_url,
    }


def _make_chunk(
    document: SchemeDocument, suffix: str, text: str, section: str, chunk_type: str
) -> Chunk:
    # Keep newlines: the fact card relies on one "Label: value" per line.
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in (text or "").splitlines()]
    text = "\n".join(line for line in lines if line).strip()
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return Chunk(
        id=f"{document.key}::{chunk_type}::{suffix}::{digest}",
        text=text,
        metadata=_metadata(document, section, chunk_type),
    )


def _fact_lines(document: SchemeDocument) -> list[str]:
    facts = document.facts
    mapping = [
        ("Scheme", facts.get("scheme_name")),
        ("Fund house", facts.get("fund_house")),
        ("Category", _category_label(facts)),
        ("Plan type", facts.get("plan_type")),
        ("Expense ratio", facts.get("expense_ratio")),
        ("Base expense ratio (excluding GST)", facts.get("base_expense_ratio")),
        ("Exit load", facts.get("exit_load")),
        ("Minimum SIP", facts.get("min_sip")),
        ("Minimum lumpsum investment", facts.get("min_lumpsum")),
        ("Minimum additional investment", facts.get("additional_investment")),
        ("Lock-in period", facts.get("lock_in")),
        ("Riskometer / risk level", facts.get("risk")),
        ("Benchmark", facts.get("benchmark")),
        ("Fund size (AUM)", facts.get("aum")),
        ("Latest NAV", _nav_line(facts)),
        ("Launch date", facts.get("launch_date")),
        ("Fund managers", facts.get("fund_managers")),
        ("Registrar and transfer agent", facts.get("registrar")),
        ("Stamp duty", facts.get("stamp_duty")),
        ("Investment objective", facts.get("objective")),
    ]
    return [f"{label}: {value}" for label, value in mapping if value not in (None, "", "Not disclosed")]


def _category_label(facts: dict[str, Any]) -> str:
    sub = facts.get("sub_category") or ""
    category = facts.get("category") or ""
    if sub and category and sub.lower() not in category.lower():
        return f"{sub} ({category})"
    return sub or category


def _nav_line(facts: dict[str, Any]) -> str:
    nav = facts.get("nav")
    if not nav:
        return ""
    nav_date = facts.get("nav_date")
    return f"{nav} as of {nav_date}" if nav_date else nav


def build_fact_chunk(document: SchemeDocument) -> Chunk:
    header = f"Key facts for {document.scheme}."
    body = "\n".join(_fact_lines(document))
    return _make_chunk(document, "0", f"{header}\n{body}", "Key facts", "facts")


def build_manager_chunk(document: SchemeDocument) -> Chunk | None:
    if not document.managers:
        return None
    lines = [f"Fund managers of {document.scheme} (all current managers):"]
    for manager in document.managers:
        since = f" — managing since {manager.since}" if manager.since else ""
        lines.append(f"{manager.name}{since}.")
        if manager.education:
            lines.append(manager.education)
        if manager.experience:
            lines.append(manager.experience)
    lines.append(f"Total managers listed on the page: {len(document.managers)}.")
    return _make_chunk(document, "0", " ".join(lines), "Fund management", "manager")


def build_section_chunks(document: SchemeDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    for index, section in enumerate(document.sections):
        if _is_noise(section):
            continue
        for part_index, part in enumerate(_pack_sentences(section.text)):
            chunks.append(
                _make_chunk(
                    document,
                    f"{index}-{part_index}",
                    f"{section.title}. {part}",
                    section.title,
                    "section",
                )
            )
    return chunks


def _is_noise(section: Section) -> bool:
    title = section.title.lower()
    text = section.text.lower()
    if any(word in title for word in ("returns", "holdings", "peer comparison", "similar funds")):
        return True
    performance_markers = ("trailing return", "annualised return", "cagr", "xirr")
    if any(marker in text for marker in performance_markers):
        return True
    return len(section.text) < MIN_CHARS


STATEMENT_TEXT = (
    "How to download a capital gains statement on Groww: "
    "1) Log in to your Groww account and open Profile. "
    "2) Go to Reports or Statements. "
    "3) Choose Capital gains statement, select the financial year, and download the PDF. "
    "This is a process guide for the Groww app; the scheme facts in this demo come from the five official Groww pages listed in the corpus."
)


def build_statement_chunk(document: SchemeDocument) -> Chunk:
    return _make_chunk(
        document, "0", STATEMENT_TEXT, "Statement download", "process"
    )


def build_amc_chunks(document: SchemeDocument) -> list[Chunk]:
    facts = document.facts
    overview = (
        f"HDFC Mutual Fund AMC overview.\n"
        f"Fund house: HDFC Mutual Fund\n"
        f"Schemes listed on the Groww AMC page: {facts.get('schemes_listed_on_page', 0)}\n"
        f"Schemes covered by this assistant: {facts.get('covered_schemes', '')}\n"
        f"Source note: {facts.get('source_note', '')}"
    )
    chunks = [
        _make_chunk(document, "0", overview, "AMC overview", "amc_facts"),
    ]
    names = facts.get("scheme_names")
    if names:
        for index, part in enumerate(_pack_sentences(f"Scheme names listed on the HDFC Mutual Fund AMC page: {names}.")):
            chunks.append(
                _make_chunk(document, f"list-{index}", part, "AMC scheme list", "amc_list")
            )
    chunks.extend(build_section_chunks(document))
    return chunks


def chunk_document(document: SchemeDocument) -> list[Chunk]:
    if document.kind == "amc":
        chunks = build_amc_chunks(document)
        chunks.append(build_statement_chunk(document))
        return chunks

    chunks = [build_fact_chunk(document)]
    manager_chunk = build_manager_chunk(document)
    if manager_chunk:
        chunks.append(manager_chunk)
    chunks.extend(build_section_chunks(document))
    return chunks


def chunk_corpus(documents: Iterable[SchemeDocument]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(chunk_document(document))
    return chunks


def validate_chunks(chunks: list[Chunk]) -> list[str]:
    problems: list[str] = []
    ids: set[str] = set()
    for chunk in chunks:
        if not chunk.text.strip():
            problems.append(f"empty text: {chunk.id}")
        if chunk.id in ids:
            problems.append(f"duplicate id: {chunk.id}")
        ids.add(chunk.id)
        url = chunk.metadata.get("source_url")
        if url not in ALLOWED_URLS:
            problems.append(f"non-allow-listed source: {chunk.id} -> {url}")
        if not chunk.metadata.get("fetched_at"):
            problems.append(f"missing fetched_at: {chunk.id}")
    return problems


def main() -> None:
    import time

    from app.stages.loader import load_corpus

    started = time.time()
    documents = load_corpus()
    chunks = chunk_corpus(documents)
    problems = validate_chunks(chunks)

    by_type: dict[str, int] = {}
    by_scheme: dict[str, int] = {}
    for chunk in chunks:
        by_type[chunk.metadata["chunk_type"]] = by_type.get(chunk.metadata["chunk_type"], 0) + 1
        by_scheme[chunk.metadata["scheme_key"]] = by_scheme.get(chunk.metadata["scheme_key"], 0) + 1

    print(f"\nChunking complete: {len(chunks)} chunks in {time.time() - started:.2f}s")
    print(f"By type:   {dict(sorted(by_type.items()))}")
    print(f"By scheme: {dict(sorted(by_scheme.items()))}")
    print(f"Validation: {'OK' if not problems else problems}")
    for chunk in chunks:
        if chunk.metadata["chunk_type"] in {"facts", "manager", "process", "amc_facts"}:
            print(f"\n[{chunk.metadata['chunk_type']}] {chunk.metadata['scheme_key']}")
            print(chunk.text[:500])


if __name__ == "__main__":
    main()
