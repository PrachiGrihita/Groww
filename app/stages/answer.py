"""Phase 7 — Answer generation.

Groq (OpenAI-compatible chat completions) with a strict facts-only prompt.
If no key is configured, or the API fails, a deterministic extractive answer
is built from the retrieved facts so the demo always works.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

from app.catalog import INTENT_LABELS
from app.config import ALLOWED_URLS, CORPUS_BY_KEY, SETTINGS
from app.models import AnswerResult, RetrievalResult, RetrievedChunk

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Groww Facts, a facts-only assistant for mutual fund scheme information.

HARD RULES:
1. Use ONLY the CONTEXT below. Never use outside knowledge and never invent numbers.
2. Answer in at most 3 short sentences. No bullet points, no headings, no markdown.
3. Give exactly one factual answer. Do not add a URL; the app displays the citation.
4. Never give investment advice, opinions, recommendations, or predictions. Never say whether to buy, sell, or hold.
5. Never calculate, compare, or claim returns/performance. If asked, say you can only share facts.
6. If asked about fund managers, list ALL managers named in the context, not just one.
7. If the context does not contain the answer, say that the detail is not on the official Groww pages in this corpus.
8. Be concise and neutral. Use Indian number formats and percentages exactly as given.
"""

USER_TEMPLATE = """QUESTION:
{question}

CONTEXT (official Groww pages; each block ends with its source):
{context}

Answer in at most 3 sentences, using only the context above."""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _format_date(value: str | None) -> str:
    if not value:
        return date.today().strftime("%d %b %Y")
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19], fmt).strftime("%d %b %Y")
        except ValueError:
            continue
    return value[:10]


def _last_updated(retrieval: RetrievalResult) -> str:
    for chunk in retrieval.chunks:
        fetched = chunk.metadata.get("fetched_at")
        if fetched:
            return _format_date(str(fetched))
    return date.today().strftime("%d %b %Y")


def build_context(chunks: list[RetrievedChunk], max_chars: int = 5000) -> str:
    blocks: list[str] = []
    used = 0
    for index, chunk in enumerate(chunks, start=1):
        header = (
            f"[{index}] {chunk.metadata.get('section', 'Fact')} "
            f"({chunk.metadata.get('scheme_key')}) "
            f"source: {chunk.metadata.get('source_url')}"
        )
        block = f"{header}\n{chunk.text}"
        if used + len(block) > max_chars:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


def _facts_from_chunks(chunks: list[RetrievedChunk]) -> dict[str, str]:
    facts: dict[str, str] = {}
    for chunk in chunks:
        if chunk.metadata.get("chunk_type") not in {"facts", "amc_facts"}:
            continue
        for line in chunk.text.splitlines():
            if ": " not in line:
                continue
            key, value = line.split(": ", 1)
            facts.setdefault(key.strip(), value.strip())
    return facts


def _scheme_name(facts: dict[str, str], retrieval: RetrievalResult) -> str:
    return facts.get("Scheme") or retrieval.scheme_name or "the scheme"


def _join_names(value: str) -> str:
    names = [part.strip() for part in value.split(",") if part.strip()]
    if len(names) <= 1:
        return names[0] if names else value
    return ", ".join(names[:-1]) + " and " + names[-1]


def _extractive_answer(retrieval: RetrievalResult) -> str:
    facts = _facts_from_chunks(retrieval.chunks)
    scheme = _scheme_name(facts, retrieval)
    intent = retrieval.intent

    if intent == "statement":
        return (
            "On Groww, log in and open Profile → Reports (or Statements) → Capital gains "
            "statement, choose the financial year, and download the PDF. This is a process "
            "guide; the scheme facts in this demo come from the official Groww pages."
        )

    if intent == "amc_overview":
        covered = (
            facts.get("Schemes covered by this assistant")
            or facts.get("covered_schemes")
            or "HDFC Large Cap, Flexi Cap, ELSS Tax Saver, and Mid Cap"
        )
        count = (
            facts.get("Schemes listed on the Groww AMC page")
            or facts.get("schemes_listed_on_page")
        )
        prefix = (
            f"Groww's HDFC AMC page lists {count} HDFC schemes"
            if count
            else "HDFC Mutual Fund is the AMC covered here"
        )
        return f"{prefix}. This demo covers {covered}."

    templates = {
        "expense_ratio": ("Expense ratio", "The expense ratio of {scheme} is {value}."),
        "exit_load": ("Exit load", "The exit load for {scheme} is {value}."),
        "min_sip": ("Minimum SIP", "The minimum SIP for {scheme} is {value}."),
        "min_lumpsum": ("Minimum lumpsum investment", "The minimum lumpsum investment for {scheme} is {value}."),
        "lock_in": ("Lock-in period", "{scheme} has a lock-in period of {value}."),
        "risk": ("Riskometer / risk level", "As per Groww, {scheme} is rated {value} risk."),
        "benchmark": ("Benchmark", "The benchmark for {scheme} is {value}."),
        "aum": ("Fund size (AUM)", "The fund size (AUM) of {scheme} is {value}."),
        "nav": ("Latest NAV", "The latest NAV of {scheme} is {value}."),
        "launch": ("Launch date", "{scheme} was launched on {value}."),
        "objective": ("Investment objective", "The investment objective of {scheme} is: {value}"),
        "manager": (
            "Fund managers",
            "The current fund managers of {scheme} are {value}.",
        ),
    }

    if intent in templates:
        label, template = templates[intent]
        value = facts.get(label)
        if value:
            if intent == "manager":
                value = _join_names(value)
            if intent == "exit_load":
                value = re.sub(r"^exit\s+load(?:\s+of|:)?\s*", "", value, flags=re.IGNORECASE).strip()
                value = value[0].upper() + value[1:] if value else value
            if intent == "risk":
                value = re.sub(r"\s+risk$", "", value, flags=re.IGNORECASE).strip()
            if intent == "lock_in" and "No lock-in" in value:
                return f"{scheme} has no lock-in period."
            return template.format(scheme=scheme, value=value).strip()

    # General fact card answer.
    pieces: list[str] = []
    if facts.get("Category"):
        pieces.append(f"{scheme} is a {facts['Category']} scheme.")
    if facts.get("Expense ratio"):
        pieces.append(f"Its expense ratio is {facts['Expense ratio']}.")
    if facts.get("Exit load"):
        pieces.append(f"Exit load: {facts['Exit load']}.")
    if facts.get("Minimum SIP"):
        pieces.append(f"Minimum SIP: {facts['Minimum SIP']}.")
    if pieces:
        return " ".join(pieces[:3])

    if retrieval.chunks:
        return _clean(retrieval.chunks[0].text)[:400]
    return (
        "That detail is not on the five official Groww pages in this demo's corpus. "
        "Please check the linked HDFC Mutual Fund page on Groww."
    )


def _strip_urls(text: str) -> str:
    # "See [source](link)" / "Source: link" disappear entirely, not just the URL.
    text = re.sub(
        r"(?i)\b(?:see|source|sources|link|refer to)\s*:?\s*\[[^\]]+\]\([^)]+\)",
        "",
        text,
    )
    text = re.sub(
        r"(?i)\b(?:see|source|sources|link|refer to)\s*:?\s*https?://\S+",
        "",
        text,
    )
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    # Drop lead-ins such as "See <removed link>." so the sentence stays clean.
    text = re.sub(
        r"\b(?:see|source|sources|link|refer to)\s*(?=[.,;!?]|$)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+([.,;!?])", r"\1", text)
    text = re.sub(r"\.{2,}", ".", text)
    return _clean(text)


def _clamp_sentences(text: str, limit: int = 3) -> str:
    text = _clean(text)
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9₹\"'])", text)
    sentences = [sentence.strip() for sentence in sentences if sentence.strip()]
    if len(sentences) <= limit:
        return text
    return " ".join(sentences[:limit])


def _strip_performance_claims(text: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept: list[str] = []
    for sentence in sentences:
        lowered = sentence.lower()
        if any(
            marker in lowered
            for marker in ("cagr", "xirr", "annualised return", "outperform", "underperform")
        ):
            continue
        kept.append(sentence)
    return _clean(" ".join(kept))


def _postprocess(text: str, retrieval: RetrievalResult) -> str:
    text = _strip_urls(text)
    text = _strip_performance_claims(text)
    text = _clamp_sentences(text)
    # A model reply that was only a link/punctuation falls back to the facts.
    if not re.search(r"[A-Za-z0-9]", text):
        text = _extractive_answer(retrieval)
    # Ensure the answer ends with punctuation.
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _managers_complete(answer: str, retrieval: RetrievalResult) -> bool:
    facts = _facts_from_chunks(retrieval.chunks)
    raw = facts.get("Fund managers", "")
    names = [name.strip() for name in raw.split(",") if name.strip()]
    if not names:
        return True
    lowered = answer.lower()
    return all(name.lower() in lowered for name in names)


def _call_groq(question: str, context: str) -> str:
    from groq import Groq

    client = Groq(api_key=SETTINGS.groq_api_key, timeout=SETTINGS.llm_timeout)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_TEMPLATE.format(question=question, context=context)},
    ]
    models = [SETTINGS.groq_model]
    if SETTINGS.groq_fallback_model and SETTINGS.groq_fallback_model != SETTINGS.groq_model:
        models.append(SETTINGS.groq_fallback_model)

    last_error: Exception | None = None
    for model in models:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=SETTINGS.llm_temperature,
                max_tokens=260,
                top_p=0.9,
            )
            content = (response.choices[0].message.content or "").strip()
            if content:
                return content
        except Exception as exc:  # noqa: BLE001 - fall back to next model
            last_error = exc
            logger.warning("Groq call failed for model %s: %s", model, exc)
    if last_error:
        raise last_error
    raise RuntimeError("Groq returned an empty response")


def generate_answer(question: str, retrieval: RetrievalResult) -> AnswerResult:
    last_updated = _last_updated(retrieval)
    source_url = retrieval.source_url if retrieval.source_url in ALLOWED_URLS else CORPUS_BY_KEY["amc"].url
    source_title = retrieval.source_title

    if not retrieval.chunks:
        return AnswerResult(
            answer=(
                "That detail is not on the five official Groww pages in this demo's corpus. "
                "Please check the linked HDFC Mutual Fund page on Groww."
            ),
            source_url=source_url,
            source_title=source_title,
            last_updated=last_updated,
            llm_used=False,
        )

    if SETTINGS.groq_api_key:
        try:
            context = build_context(retrieval.chunks)
            raw = _call_groq(question, context)
            answer = _postprocess(raw, retrieval)
            if retrieval.intent == "manager" and not _managers_complete(answer, retrieval):
                answer = _extractive_answer(retrieval)
            return AnswerResult(
                answer=answer,
                source_url=source_url,
                source_title=source_title,
                last_updated=last_updated,
                llm_used=True,
                used_chunks=[chunk.id for chunk in retrieval.chunks],
            )
        except Exception as exc:  # noqa: BLE001 - deterministic fallback
            logger.warning("LLM unavailable, using extractive answer: %s", exc)

    answer = _postprocess(_extractive_answer(retrieval), retrieval)
    return AnswerResult(
        answer=answer,
        source_url=source_url,
        source_title=source_title,
        last_updated=last_updated,
        llm_used=False,
        used_chunks=[chunk.id for chunk in retrieval.chunks],
    )


def build_refusal_answer(
    message: str, source_url: str, source_title: str, chunks: list[RetrievedChunk] | None = None
) -> AnswerResult:
    return AnswerResult(
        answer=message,
        source_url=source_url,
        source_title=source_title,
        last_updated=_format_date(
            chunks[0].metadata.get("fetched_at") if chunks else date.today().isoformat()
        ),
        llm_used=False,
    )


def intent_label(intent: str) -> str:
    return INTENT_LABELS.get(intent, intent.replace("_", " ").title())
