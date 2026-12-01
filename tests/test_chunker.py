"""Chunking tests against the committed snapshots."""

from app.stages.chunker import chunk_corpus, validate_chunks
from app.stages.loader import load_corpus


def _chunks():
    documents = load_corpus(allow_live=False)
    return documents, chunk_corpus(documents)


def test_five_pages_load_from_snapshots():
    documents, _ = _chunks()
    assert len(documents) == 5
    assert {document.key for document in documents} == {
        "amc",
        "hdfc-large-cap",
        "hdfc-flexi-cap",
        "hdfc-elss",
        "hdfc-mid-cap",
    }


def test_fact_chunk_per_scheme_has_source_and_numbers():
    _, chunks = _chunks()
    fact_chunks = [chunk for chunk in chunks if chunk.metadata["chunk_type"] == "facts"]
    assert len(fact_chunks) == 4
    for chunk in fact_chunks:
        assert "Expense ratio:" in chunk.text
        assert "Exit load:" in chunk.text
        assert chunk.metadata["source_url"].startswith("https://groww.in/mutual-funds/")
        assert chunk.metadata["fetched_at"]


def test_elss_lock_in_and_benchmark():
    _, chunks = _chunks()
    elss = next(chunk for chunk in chunks if chunk.metadata["scheme_key"] == "hdfc-elss" and chunk.metadata["chunk_type"] == "facts")
    assert "3 years" in elss.text
    assert "NIFTY 500" in elss.text


def test_manager_chunk_lists_all_managers():
    documents, chunks = _chunks()
    for document in documents:
        if document.kind != "scheme":
            continue
        manager_chunk = next(
            chunk for chunk in chunks
            if chunk.metadata["scheme_key"] == document.key and chunk.metadata["chunk_type"] == "manager"
        )
        for manager in document.managers:
            assert manager.name in manager_chunk.text


def test_validation_and_citations():
    _, chunks = _chunks()
    assert validate_chunks(chunks) == []
    assert all(chunk.metadata["source_url"] in {
        "https://groww.in/mutual-funds/amc/hdfc-mutual-funds",
        "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
        "https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth",
        "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
        "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
    } for chunk in chunks)


def test_no_performance_sections_indexed():
    _, chunks = _chunks()
    forbidden = ("trailing return", "annualised return", "cagr", "xirr")
    for chunk in chunks:
        lowered = chunk.text.lower()
        assert not any(marker in lowered for marker in forbidden)
