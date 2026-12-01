"""Scheme catalogue, typo normalisation, and intent detection.

This module is deliberately dependency-free (stdlib only) so it can be unit
tested quickly. It powers change request 20.2: understand scheme names even
when the spelling, spacing, or letter case is wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher, get_close_matches

from app.config import CORPUS, SCHEME_PAGES

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

# Common misspellings seen in mutual-fund questions. Keys are normalised
# (lowercase, punctuation removed) and values are canonical phrases.
TYPO_PHRASES: dict[str, str] = {
    "expence": "expense",
    "expences": "expense",
    "expence ratio": "expense ratio",
    "expenseratio": "expense ratio",
    "exp ratio": "expense ratio",
    "expence rato": "expense ratio",
    "exitload": "exit load",
    "exit lode": "exit load",
    "exite load": "exit load",
    "exi load": "exit load",
    "lockin": "lock in",
    "lock in period": "lock in",
    "lockin period": "lock in",
    "lok in": "lock in",
    "minimun": "minimum",
    "minumum": "minimum",
    "minimun sip": "minimum sip",
    "sip amount": "minimum sip",
    "lump sum": "lumpsum",
    "lumpsom": "lumpsum",
    "riskometre": "riskometer",
    "riskometer": "risk",
    "bench mark": "benchmark",
    "benchmrk": "benchmark",
    "banchmark": "benchmark",
    "manger": "manager",
    "managr": "manager",
    "mangers": "managers",
    "mangager": "manager",
    "fund manger": "fund manager",
    "fund managr": "fund manager",
    "who manage": "who manages",
    "stetement": "statement",
    "statment": "statement",
    "capital gain statement": "capital gains statement",
    "tax saver": "elss",
    "taxsaver": "elss",
    "tax saving": "elss",
    "largecap": "large cap",
    "midcap": "mid cap",
    "flexicap": "flexi cap",
    "hdfc larg cap": "hdfc large cap",
    "hdfc lareg cap": "hdfc large cap",
    "hdfc largecap fund": "hdfc large cap",
    "hdfc midcap fund": "hdfc mid cap",
    "hdfc flexicap fund": "hdfc flexi cap",
    "hdfc tax saver fund": "hdfc elss",
    "hdfc taxsaver": "hdfc elss",
    "hdfc ec": "hdfc elss",
    "hdfc equity": "hdfc flexi cap",
    "hdfc large cap fund direct growth": "hdfc large cap",
    "hdfc flexi cap fund direct plan growth": "hdfc flexi cap",
    "hdfc elss tax saver fund direct plan growth": "hdfc elss",
    "hdfc mid cap fund direct growth": "hdfc mid cap",
    "hdfc large cap direct growth": "hdfc large cap",
    "hdfc mid cap direct growth": "hdfc mid cap",
    "growth": "",
    "direct plan": "",
    "direct": "",
    "plan": "",
}

# Vocabulary used for token-level fuzzy repair.
_VOCAB = {
    "expense", "ratio", "exit", "load", "minimum", "sip", "lumpsum", "lock",
    "risk", "riskometer", "benchmark", "manager", "managers", "aum", "assets",
    "launch", "objective", "statement", "capital", "gains", "download",
    "large", "cap", "mid", "flexi", "elss", "equity", "tax", "saver", "saving",
    "hdfc", "mutual", "fund", "amc", "house", "about", "scheme", "nav",
    "performance", "returns", "return", "expense", "ter", "corpus", "size",
    "held", "holding", "portfolio", "cost", "charge", "charges", "redemption",
    "invest", "investment", "monthly", "one", "time", "total", "current",
    "who", "manages", "many", "are", "the", "of", "for", "on", "in", "is",
}


def normalize(text: str) -> str:
    """Lowercase, strip punctuation, expand known typos, squeeze whitespace."""
    value = (text or "").lower()
    value = value.replace("&", " and ")
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()

    # Phrase-level replacements, longest first.
    for phrase in sorted(TYPO_PHRASES, key=len, reverse=True):
        if phrase and phrase in value:
            value = value.replace(phrase, TYPO_PHRASES[phrase])
    value = re.sub(r"\s+", " ", value).strip()

    # Token-level fuzzy repair for unknown words.
    tokens = []
    for token in value.split():
        if token.isdigit() or len(token) < 4 or token in _VOCAB:
            tokens.append(token)
            continue
        match = get_close_matches(token, _VOCAB, n=1, cutoff=0.84)
        tokens.append(match[0] if match else token)
    return " ".join(tokens)


# ---------------------------------------------------------------------------
# Scheme detection
# ---------------------------------------------------------------------------


@dataclass
class SchemeMatch:
    key: str | None
    name: str | None
    score: float
    candidates: list[str]


def _alias_score(alias: str, text: str, text_tokens: list[str]) -> float:
    alias_norm = normalize(alias)
    if not alias_norm:
        return 0.0
    if f" {alias_norm} " in f" {text} ":
        # Prefer longer, more specific aliases.
        return 0.90 + min(0.09, len(alias_norm.split()) * 0.03)
    alias_tokens = alias_norm.split()
    matched = 0.0
    for token in alias_tokens:
        if token in text_tokens:
            matched += 1.0
        else:
            best = max((SequenceMatcher(None, token, t).ratio() for t in text_tokens), default=0.0)
            if best >= 0.84:
                matched += best
        matched = min(matched, float(len(alias_tokens)))
    coverage = matched / len(alias_tokens)
    # Full-scheme similarity catches "hdfc largecap fund dirct growth".
    whole = SequenceMatcher(None, alias_norm, text).ratio()
    return max(coverage * 0.92, whole)


def detect_scheme(text: str) -> SchemeMatch:
    """Return the best matching corpus scheme for a question."""
    norm = normalize(text)
    tokens = norm.split()
    scores: list[tuple[float, str, str]] = []

    for page in CORPUS:
        best = 0.0
        for alias in page.aliases:
            best = max(best, _alias_score(alias, norm, tokens))
        # Canonical names also act as aliases, helpful for full-name queries.
        best = max(best, _alias_score(page.scheme, norm, tokens) * 0.98)
        scores.append((best, page.key, page.short_name))

    scores.sort(reverse=True)
    top_score, top_key, _ = scores[0]
    runner_up = scores[1][0] if len(scores) > 1 else 0.0

    # A bare "hdfc" is not enough to pick a scheme.
    if top_score < 0.80:
        return SchemeMatch(None, None, top_score, [])

    # ELSS is often referred to by its tax-saving purpose only.
    if "elss" in tokens or ("lock" in tokens and "tax" in tokens):
        return SchemeMatch("hdfc-elss", "HDFC ELSS Tax Saver Fund", 0.95, [])

    if top_score - runner_up < 0.04 and top_score < 0.93:
        candidates = [name for score, _, name in scores if score >= 0.80]
        return SchemeMatch(None, None, top_score, candidates)

    name = next(page.short_name for page in CORPUS if page.key == top_key)
    return SchemeMatch(top_key, name, min(top_score, 0.99), [])


# ---------------------------------------------------------------------------
# Intent detection
# ---------------------------------------------------------------------------

INTENTS: dict[str, tuple[str, ...]] = {
    "statement": (
        "capital gains statement", "capital gain statement", "statement",
        "download statement", "tax statement", "report", "download report",
        "annual statement", "account statement",
    ),
    "expense_ratio": (
        "expense ratio", "total expense ratio", "ter", "expense", "expense ratio",
        "fund cost", "cost of fund",
    ),
    "exit_load": (
        "exit load", "exit", "redemption charge", "redemption fee", "withdrawal charge",
        "early withdrawal", "exit load percentage",
    ),
    "min_sip": (
        "minimum sip", "min sip", "sip", "systematic investment", "monthly investment",
        "sip amount", "minimum monthly",
    ),
    "min_lumpsum": (
        "minimum lumpsum", "minimum investment", "lumpsum", "lump sum", "one time investment",
        "minimum amount", "min investment",
    ),
    "lock_in": (
        "lock in", "lockin", "lock in period", "elss lock", "lock period",
        "locking period", "3 year lock", "three year lock",
    ),
    "risk": (
        "riskometer", "risk", "risky", "risk level", "how risky", "risk rating",
        "very high risk",
    ),
    "benchmark": (
        "benchmark", "index", "tracking index", "benchmark index", "compared against",
    ),
    "manager": (
        "fund manager", "fund managers", "manager", "managed by", "who manages",
        "who is the manager", "fund management", "fund managment",
    ),
    "aum": (
        "aum", "assets under management", "fund size", "size of the fund", "corpus",
        "fund corpus",
    ),
    "launch": (
        "launch", "launched", "inception", "started", "since when", "when was",
        "launch date",
    ),
    "objective": (
        "objective", "investment objective", "strategy", "what does it invest",
        "where does it invest", "investment style",
    ),
    "nav": ("nav", "net asset value", "latest nav"),
    "amc_overview": (
        "about hdfc mutual fund", "hdfc mutual fund", "fund house", "amc",
        "total schemes", "how many schemes",
    ),
    "general": (
        "details", "about the fund", "tell me about", "overview", "key facts",
        "information", "info",
    ),
}

# Additional search terms improve embedding recall per intent.
INTENT_EXPANSIONS: dict[str, str] = {
    "expense_ratio": "expense ratio total expense ratio TER percentage",
    "exit_load": "exit load redemption charge percentage",
    "min_sip": "minimum SIP investment amount monthly",
    "min_lumpsum": "minimum lumpsum investment amount one time",
    "lock_in": "lock in period ELSS three years",
    "risk": "riskometer risk level very high",
    "benchmark": "benchmark index NIFTY",
    "manager": "fund manager fund management person name tenure",
    "aum": "assets under management fund size AUM crore",
    "launch": "launch date inception scheme started",
    "objective": "investment objective scheme seeks to",
    "nav": "latest NAV net asset value",
    "amc_overview": "HDFC Mutual Fund AMC fund house overview",
    "statement": "capital gains statement download reports",
    "general": "key facts scheme details",
}

INTENT_LABELS: dict[str, str] = {
    "expense_ratio": "Expense ratio",
    "exit_load": "Exit load",
    "min_sip": "Minimum SIP",
    "min_lumpsum": "Minimum lumpsum",
    "lock_in": "Lock-in period",
    "risk": "Riskometer",
    "benchmark": "Benchmark",
    "manager": "Fund managers",
    "aum": "Fund size (AUM)",
    "launch": "Launch date",
    "objective": "Investment objective",
    "nav": "Latest NAV",
    "amc_overview": "AMC overview",
    "statement": "Statement download",
    "general": "Key facts",
}


@dataclass
class IntentMatch:
    intent: str
    score: float
    label: str


def _keyword_score(keyword: str, norm: str, tokens: list[str]) -> float:
    if f" {keyword} " in f" {norm} ":
        return 1.0 + 0.1 * len(keyword.split())
    keyword_tokens = keyword.split()
    if not keyword_tokens:
        return 0.0
    matched = 0
    for token in keyword_tokens:
        if token in tokens:
            matched += 1
        else:
            best = max((SequenceMatcher(None, token, t).ratio() for t in tokens), default=0.0)
            if best >= 0.86:
                matched += 1
    return matched / len(keyword_tokens)


def detect_intent(text: str) -> IntentMatch:
    norm = normalize(text)
    tokens = norm.split()
    scores: dict[str, float] = {intent: 0.0 for intent in INTENTS}

    for intent, keywords in INTENTS.items():
        for keyword in keywords:
            scores[intent] = max(scores[intent], _keyword_score(normalize(keyword), norm, tokens))

    # Disambiguate common overlaps.
    if "capital gain" in norm and "statement" in norm:
        scores["statement"] = max(scores["statement"], 1.5)
    if "exit" in tokens and "load" in tokens:
        scores["exit_load"] = max(scores["exit_load"], 1.4)
    if "fund manager" in norm or "managers" in tokens:
        scores["manager"] = max(scores["manager"], 1.4)
    if "expense" in tokens or "expence" in tokens:
        scores["expense_ratio"] = max(scores["expense_ratio"], 1.4)
    if "lock" in tokens and ("in" in tokens or "elss" in tokens):
        scores["lock_in"] = max(scores["lock_in"], 1.4)
    if "minimum" in tokens and "sip" in tokens:
        scores["min_sip"] = max(scores["min_sip"], 1.5)

    # Bare scheme + "fund" with no explicit intent → general.
    best_intent = max(scores, key=scores.get)
    best_score = scores[best_intent]
    if best_score <= 0:
        return IntentMatch("general", 0.0, INTENT_LABELS["general"])

    # "about hdfc" should not be hijacked by the word "fund".
    if best_intent == "amc_overview" and scores["general"] > scores["amc_overview"]:
        best_intent = "general"
        best_score = scores["general"]

    return IntentMatch(best_intent, min(best_score, 2.0), INTENT_LABELS[best_intent])


def build_search_query(text: str, scheme_key: str | None, intent: str) -> str:
    parts: list[str] = []
    if scheme_key:
        page = next((p for p in CORPUS if p.key == scheme_key), None)
        if page:
            parts.append(page.scheme)
    parts.append(text)
    expansion = INTENT_EXPANSIONS.get(intent)
    if expansion:
        parts.append(expansion)
    return " ".join(parts).strip()


def scheme_cards() -> list[dict[str, str]]:
    return [
        {
            "key": page.key,
            "name": page.scheme,
            "short_name": page.short_name,
            "category": page.category,
            "url": page.url,
            "kind": page.kind,
        }
        for page in CORPUS
    ]


def covered_scheme_names() -> list[str]:
    return [page.short_name for page in SCHEME_PAGES]
