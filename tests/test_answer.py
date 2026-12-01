"""Answer-stage unit tests: extraction, citation safety, sentence clamp."""

import re

from app.models import RetrievalResult, RetrievedChunk
from app.stages.answer import (
    _clamp_sentences,
    _extractive_answer,
    _managers_complete,
    _postprocess,
    _strip_urls,
    build_context,
)


def _fact_chunk() -> RetrievedChunk:
    text = "\n".join(
        [
            "Key facts for HDFC ELSS Tax Saver Fund Direct Plan Growth.",
            "Scheme: HDFC ELSS Tax Saver Fund Direct Plan Growth",
            "Category: ELSS (Equity)",
            "Expense ratio: 1.18%",
            "Exit load: Nil",
            "Minimum SIP: ₹500",
            "Lock-in period: 3 years (statutory ELSS lock-in)",
            "Riskometer / risk level: Very High",
            "Benchmark: NIFTY 500 Total Return Index (NIFTY 500 TRI)",
            "Fund managers: Amar Kalkundrikar, Dhruv Muchhal",
        ]
    )
    return RetrievedChunk(
        id="elss::facts",
        text=text,
        metadata={
            "chunk_type": "facts",
            "scheme_key": "hdfc-elss",
            "section": "Key facts",
            "source_url": "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
            "fetched_at": "2026-12-01",
        },
        distance=0.1,
        score=0.9,
    )


def _retrieval(intent: str, chunks=None) -> RetrievalResult:
    return RetrievalResult(
        scheme_key="hdfc-elss",
        scheme_name="HDFC ELSS Tax Saver Fund",
        scheme_score=0.95,
        intent=intent,
        intent_score=1.4,
        chunks=chunks if chunks is not None else [_fact_chunk()],
        confidence=0.9,
        query="q",
        source_url="https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
        source_title="HDFC ELSS Tax Saver Fund",
    )


def test_expense_ratio_extractive():
    answer = _extractive_answer(_retrieval("expense_ratio"))
    assert "1.18%" in answer
    assert answer.startswith("The expense ratio")


def test_lock_in_extractive():
    answer = _extractive_answer(_retrieval("lock_in"))
    assert "3 years" in answer


def test_risk_extractive_no_double_risk():
    answer = _extractive_answer(_retrieval("risk"))
    assert "Very High risk" in answer
    assert "risk risk" not in answer


def test_manager_extractive_lists_all():
    answer = _extractive_answer(_retrieval("manager"))
    assert "Amar Kalkundrikar" in answer
    assert "Dhruv Muchhal" in answer
    assert " and " in answer


def test_managers_complete_check():
    retrieval = _retrieval("manager")
    assert _managers_complete("Amar Kalkundrikar and Dhruv Muchhal manage it.", retrieval)
    assert not _managers_complete("Amar Kalkundrikar manages it.", retrieval)


def test_postprocess_strips_urls_and_clamps():
    raw = (
        "The expense ratio is 1.18%. See https://example.com/x. "
        "It is a factual figure. This fourth sentence must go. Fifth too."
    )
    clean = _postprocess(raw, _retrieval("expense_ratio"))
    assert "http" not in clean
    assert "See" not in clean
    assert "Fifth" not in clean
    # Count sentence terminators, not the dot inside "1.18%".
    assert len(re.findall(r"[.!?](?=\s|$)", clean)) <= 3


def test_postprocess_removes_performance_sentences():
    raw = "The expense ratio is 1.18%. Its 3-year CAGR is 14%."
    clean = _postprocess(raw, _retrieval("expense_ratio"))
    assert "CAGR" not in clean
    assert "1.18%" in clean


def test_strip_urls_handles_markdown():
    assert "http" not in _strip_urls("See [source](https://groww.in/x).")


def test_context_has_single_source_label():
    context = build_context([_fact_chunk()])
    assert "source: https://groww.in/" in context
    assert "Expense ratio" in context
