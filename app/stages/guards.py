"""Phase 6 — Guards.

Order: PII → advice → performance → scope. Guards run BEFORE retrieval is
sent to the LLM. PII values are never echoed, logged, or stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.catalog import detect_intent, detect_scheme
from app.config import CORPUS_BY_KEY
from app.models import GuardResult, RetrievalResult

AMC_URL = CORPUS_BY_KEY["amc"].url
AMC_TITLE = CORPUS_BY_KEY["amc"].short_name

# ---------------------------------------------------------------------------
# PII
# ---------------------------------------------------------------------------

PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
AADHAAR_RE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s\-]?)?[6-9]\d{9}(?!\d)")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
CARD_RE = re.compile(r"\b(?:\d[ -]?){15,19}\b")
OTP_RE = re.compile(r"\b(?:otp|one[\s-]?time[\s-]?password)\b[\s:is\-]*\d{4,8}\b", re.IGNORECASE)
ACCOUNT_RE = re.compile(
    r"\b(?:a/?c|account|acct|bank account)\s*(?:no\.?|number|#)?\s*[:\-]?\s*\d{8,18}\b",
    re.IGNORECASE,
)
AADHAAR_CONTEXT_RE = re.compile(r"\b(?:aadhaar|aadhar|uidai)\b", re.IGNORECASE)
PAN_CONTEXT_RE = re.compile(r"\b(?:pan|permanent account number)\b", re.IGNORECASE)


def detect_pii(text: str) -> str | None:
    """Return the PII type only (never the value) or ``None``."""
    if PAN_RE.search(text) or (PAN_CONTEXT_RE.search(text) and re.search(r"\b[A-Z0-9]{10}\b", text)):
        return "PAN"
    if EMAIL_RE.search(text):
        return "email"
    if IFSC_RE.search(text):
        return "bank account / IFSC"
    if OTP_RE.search(text):
        return "OTP"
    if ACCOUNT_RE.search(text):
        return "bank account number"
    if AADHAAR_RE.search(text) or (AADHAAR_CONTEXT_RE.search(text) and re.search(r"\b\d{8,12}\b", text)):
        return "Aadhaar"
    if PHONE_RE.search(text) or (re.search(r"\b(?:phone|mobile|contact)\b", text, re.I) and re.search(r"\b\d{10}\b", text)):
        return "phone number"
    if CARD_RE.search(text):
        return "card number"
    return None


# ---------------------------------------------------------------------------
# Advice / opinion
# ---------------------------------------------------------------------------

ADVICE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bshould\s+(?:i|we|you)\b.*\b(?:buy|sell|hold|invest|redeem|switch|start|stop|exit)\b",
        r"\b(?:buy|sell|hold|invest|redeem|switch)\s+(?:this|it|now|today|hdfc|the fund)\b",
        r"\b(?:best|worst|better|good|bad|safe|risky)\s+(?:fund|scheme|option|investment)\b",
        r"\bis\s+(?:it|this|the fund)\s+(?:a\s+)?(?:good|bad|safe|worth)\b",
        r"\b(?:recommend|recommendation|suggest|suggestion|advice|advisory)\b",
        r"\bportfolio\b|\ballocation\b|\ballocate\b|\basset allocation\b",
        r"\bwhere\s+should\s+i\s+invest\b",
        r"\bwhich\s+fund\s+(?:is|should|to)\b",
        r"\bwill\s+(?:it|this|the fund)\s+(?:go up|rise|fall|give)\b",
        r"\bpredict(?:ion)?\b|\bforecast\b",
        r"\b(?:kharid|bech|karna chahiye|lena chahiye)\b",
    )
)

# Factual phrases that contain advice trigger words but must not be blocked.
FACTUAL_EXCEPTIONS = (
    "exit load",
    "capital gain",
    "statement",
    "minimum sip",
    "sip amount",
    "how to download",
    "download",
    "riskometer",
    "expense ratio",
)


def is_advice(text: str) -> bool:
    lowered = text.lower()
    if any(phrase in lowered for phrase in FACTUAL_EXCEPTIONS):
        # Still block explicit recommendation language.
        return bool(
            re.search(
                r"\bshould\s+i\s+(?:buy|sell|invest|hold|switch)\b|\brecommend\b|\bportfolio\b",
                lowered,
            )
        )
    return any(pattern.search(text) for pattern in ADVICE_PATTERNS)


# ---------------------------------------------------------------------------
# Performance
# ---------------------------------------------------------------------------

PERFORMANCE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\breturns?\b",
        r"\bcagr\b",
        r"\bxirr\b",
        r"\bannuali[sz]ed\b",
        r"\boutperform\b|\bunderperform\b",
        r"\bprofit\b|\bhow much (?:will|would|can) i (?:make|earn|get)\b",
        r"\bcompare\b.*\b(?:fund|scheme|return|performance)\b",
        r"\bwhich\s+fund\s+(?:gave|gives|has given|will give)\b",
        r"\b(?:1|3|5|10)[\s-]?year\s+return\b",
    )
)


def is_performance_question(text: str) -> bool:
    lowered = text.lower()
    intent = detect_intent(text).intent
    if intent == "statement" or ("capital gain" in lowered and "statement" in lowered):
        return False
    # A bare "exit load" question is factual, not performance.
    if intent == "exit_load":
        return False
    return any(pattern.search(text) for pattern in PERFORMANCE_PATTERNS)


# ---------------------------------------------------------------------------
# Scope / meta
# ---------------------------------------------------------------------------

GREETING_RE = re.compile(
    r"^\s*(?:hi+|hello+|hey+|hola|namaste|good (?:morning|afternoon|evening)|"
    r"who are you|what can you do|what do you do|help|start|thanks?|thank you)\s*[!?.]*\s*$",
    re.IGNORECASE,
)

DOMAIN_WORDS = (
    "fund", "scheme", "mutual", "hdfc", "amc", "expense", "sip", "nav",
    "elss", "tax", "lock", "risk", "benchmark", "manager", "statement",
    "exit", "load", "lumpsum", "asset", "aum", "capital", "gain", "invest",
    "redemption", "portfolio", "equity", "large cap", "mid cap", "flexi",
)


def is_greeting(text: str) -> bool:
    return bool(GREETING_RE.match(text.strip()))


def is_out_of_scope(text: str, retrieval: RetrievalResult | None = None) -> bool:
    if is_greeting(text):
        return False
    lowered = text.lower()
    has_domain_word = any(word in lowered for word in DOMAIN_WORDS)
    if not has_domain_word and retrieval is not None and not retrieval.chunks:
        return True
    if not has_domain_word and detect_scheme(text).key is None:
        return True
    return False


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def _link_for(text: str) -> tuple[str, str]:
    match = detect_scheme(text)
    if match.key and match.key in CORPUS_BY_KEY:
        page = CORPUS_BY_KEY[match.key]
        return page.url, page.short_name
    return AMC_URL, AMC_TITLE


def run_guards(text: str, retrieval: RetrievalResult | None = None) -> GuardResult:
    pii_type = detect_pii(text)
    if pii_type:
        return GuardResult(
            blocked=True,
            guard_type="pii",
            message=(
                f"For your privacy, please don't share your {pii_type} or any personal "
                "financial details. I can still answer factual scheme questions without "
                "any personal information."
            ),
            source_url=AMC_URL,
            source_title=AMC_TITLE,
            flags=["pii"],
        )

    if is_advice(text):
        url, title = _link_for(text)
        return GuardResult(
            blocked=True,
            guard_type="advice",
            message=(
                "I can only share factual scheme details and can't recommend whether to "
                "buy, sell, or hold any fund. For official scheme information, see the "
                "linked Groww page."
            ),
            source_url=url,
            source_title=title,
            flags=["advice"],
        )

    if is_performance_question(text):
        url, title = _link_for(text)
        return GuardResult(
            blocked=True,
            guard_type="performance",
            message=(
                "I can't calculate or compare returns; I only report facts published on "
                "the official Groww pages. The linked scheme page has the official "
                "performance information."
            ),
            source_url=url,
            source_title=title,
            flags=["performance"],
        )

    if is_out_of_scope(text, retrieval):
        return GuardResult(
            blocked=True,
            guard_type="scope",
            message=(
                "That question is outside this demo's scope, which covers factual details "
                "for five HDFC Mutual Fund pages on Groww. Try asking about expense ratio, "
                "exit load, minimum SIP, lock-in, riskometer, benchmark, or fund managers."
            ),
            source_url=AMC_URL,
            source_title=AMC_TITLE,
            flags=["scope"],
        )

    return GuardResult(
        blocked=False,
        guard_type=None,
        message="",
        source_url=AMC_URL,
        source_title=AMC_TITLE,
        flags=[],
    )


def greeting_answer() -> str:
    return (
        "Hi! I answer factual questions about five HDFC Mutual Fund schemes on Groww — "
        "expense ratio, exit load, minimum SIP, ELSS lock-in, riskometer, benchmark, "
        "fund managers, and statement downloads. Try: \"What is the expense ratio of "
        "HDFC Large Cap Fund?\""
    )
