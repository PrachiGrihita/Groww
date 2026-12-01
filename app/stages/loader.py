"""Phase 1 — Loading.

Fetches exactly the five allow-listed Groww pages (or their committed HTML
snapshots), then extracts:

* the embedded scheme JSON (exact numbers, benchmark, managers, AUM, ...)
* readable page sections (objective, fund management, exit load & tax, ...)
* provenance (source URL, title, fetch date, live vs snapshot)

It never follows links discovered in the HTML.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from app.config import ALLOWED_URLS, CORPUS, CorpusPage, SETTINGS
from app.models import Manager, SchemeDocument, Section

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

# Sections containing performance claims are deliberately excluded; the
# assistant must not compute or compare returns.
SKIP_SECTION_HINTS = (
    "returns and rankings",
    "return and ranking",
    "holdings",
    "portfolio",
    "peer comparison",
    "similar funds",
    "fund performance",
    "trailing returns",
    "sip calculator",
)

BOILERPLATE_PREFIXES = (
    "invest in ", "groww", "stocks", "mutual funds", "log in", "sign up",
    "start sip", "compare", "view details", "read more", "calculate",
    "explore", "download", "switch to direct", "help", "blog",
)


def _cache_path(page: CorpusPage) -> Path:
    return SETTINGS.sources_dir / f"{page.slug}.html"


def _clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fetch_page(page: CorpusPage, force: bool = False) -> tuple[str, str]:
    """Return ``(html, mode)`` where mode is ``live`` or ``snapshot``.

    Only URLs in the hard allow-list are ever requested.
    """
    if page.url not in ALLOWED_URLS:
        raise ValueError(f"Refusing to fetch non-allow-listed URL: {page.url}")

    cache = _cache_path(page)
    if not SETTINGS.allow_live_fetch:
        if cache.exists():
            return cache.read_text(encoding="utf-8", errors="ignore"), "snapshot"
        raise FileNotFoundError(f"No snapshot for {page.key} and live fetch disabled")

    if not force and cache.exists():
        # Use the snapshot when it is fresh (same day) to keep demo fast and
        # avoid hammering Groww; still allow a forced refresh.
        age_hours = (time.time() - cache.stat().st_mtime) / 3600
        if age_hours < 24:
            return cache.read_text(encoding="utf-8", errors="ignore"), "snapshot"

    try:
        response = requests.get(
            page.url,
            headers=HEADERS,
            timeout=SETTINGS.fetch_timeout,
            allow_redirects=True,
        )
        response.raise_for_status()
        html = response.text
        if len(html) < 10_000 or "<html" not in html.lower():
            raise ValueError("unexpected response body")
        cache.write_text(html, encoding="utf-8")
        return html, "live"
    except Exception as exc:  # noqa: BLE001 - fallback is intentional
        if cache.exists():
            print(f"[loader] live fetch failed for {page.key} ({exc}); using snapshot")
            return cache.read_text(encoding="utf-8", errors="ignore"), "snapshot"
        raise


def _extract_next_data(html: str) -> dict[str, Any]:
    match = re.search(
        r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL
    )
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}


def _walk_dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_dicts(child)


def _extract_scheme_json(html: str, page: CorpusPage) -> dict[str, Any]:
    data = _extract_next_data(html)
    candidates = [
        item
        for item in _walk_dicts(data)
        if "scheme_name" in item and "expense_ratio" in item
    ]
    if not candidates:
        return {}

    def rank(item: dict[str, Any]) -> tuple[int, int, int]:
        matches_slug = int(item.get("search_id") == page.slug)
        matches_house = int("hdfc" in str(item.get("fund_house", "")).lower())
        return (matches_slug, len(item), matches_house)

    return max(candidates, key=rank)


def _extract_amc_schemes(html: str) -> list[dict[str, Any]]:
    data = _extract_next_data(html)
    seen: dict[str, dict[str, Any]] = {}
    for item in _walk_dicts(data):
        if (
            item.get("scheme_name")
            and item.get("expense_ratio") is not None
            and "hdfc" in str(item.get("fund_house", "")).lower()
        ):
            seen.setdefault(item["scheme_name"], item)
    return list(seen.values())


def _extract_managers(scheme_json: dict[str, Any]) -> list[Manager]:
    managers: list[Manager] = []
    for item in scheme_json.get("fund_manager_details") or []:
        name = _clean(str(item.get("person_name") or ""))
        if not name:
            continue
        since = None
        raw_date = item.get("date_from")
        if raw_date:
            try:
                parsed = datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
                since = parsed.strftime("%b %Y")
            except ValueError:
                since = str(raw_date)[:10]
        managers.append(
            Manager(
                name=name,
                since=since,
                education=_clean(str(item.get("education") or "")) or None,
                experience=_clean(str(item.get("experience") or "")) or None,
            )
        )
    return managers


def _extract_risk(scheme_json: dict[str, Any]) -> str:
    meta = str(scheme_json.get("meta_desc") or "")
    match = re.search(r"Risk is ([A-Za-z ]{3,30})", meta)
    if match:
        return _clean(match.group(1)).title()
    nfo_risk = scheme_json.get("nfo_risk")
    if nfo_risk:
        return _clean(str(nfo_risk))
    return "Not disclosed on source page"


def _format_inr(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "Not disclosed"
    if number >= 1000:
        return f"₹{number:,.2f} crore"
    return f"₹{number:,.2f} crore"


def _format_amount(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "Not disclosed"
    if number.is_integer():
        return f"₹{int(number):,}"
    return f"₹{number:,.2f}"


def _scheme_facts(scheme_json: dict[str, Any], managers: list[Manager]) -> dict[str, Any]:
    sub_category = _clean(str(scheme_json.get("sub_category") or ""))
    risk = _extract_risk(scheme_json)
    benchmark = _clean(str(scheme_json.get("benchmark_name") or scheme_json.get("benchmark") or ""))
    benchmark_short = _clean(str(scheme_json.get("benchmark") or ""))
    lock_in = (
        "3 years (statutory ELSS lock-in)"
        if "elss" in sub_category.lower()
        else "No lock-in"
    )
    manager_names = ", ".join(manager.name for manager in managers) or _clean(
        str(scheme_json.get("fund_manager") or "Not disclosed")
    )
    nav_date = _clean(str(scheme_json.get("nav_date") or ""))
    try:
        nav_date = datetime.strptime(nav_date, "%d-%b-%Y").strftime("%d %b %Y")
    except ValueError:
        pass

    return {
        "scheme_name": _clean(str(scheme_json.get("scheme_name") or "")),
        "fund_house": _clean(str(scheme_json.get("fund_house") or "HDFC Mutual Fund")),
        "category": _clean(str(scheme_json.get("category") or "")),
        "sub_category": sub_category,
        "plan_type": _clean(str(scheme_json.get("plan_type") or "Direct")),
        "scheme_type": _clean(str(scheme_json.get("scheme_type") or "Growth")),
        "expense_ratio": f"{scheme_json.get('expense_ratio')}%",
        "base_expense_ratio": f"{scheme_json.get('base_expense_ratio')}%"
        if scheme_json.get("base_expense_ratio")
        else None,
        "exit_load": _clean(str(scheme_json.get("exit_load") or "Not disclosed")),
        "min_sip": _format_amount(scheme_json.get("min_sip_investment")),
        "min_lumpsum": _format_amount(scheme_json.get("min_investment_amount")),
        "additional_investment": _format_amount(scheme_json.get("mini_additional_investment")),
        "lock_in": lock_in,
        "risk": risk,
        "benchmark": benchmark + (f" ({benchmark_short})" if benchmark_short and benchmark_short not in benchmark else ""),
        "benchmark_short": benchmark_short,
        "aum": _format_inr(scheme_json.get("aum")),
        "nav": f"₹{scheme_json.get('nav'):,.2f}" if scheme_json.get("nav") else "Not disclosed",
        "nav_date": nav_date,
        "launch_date": _clean(str(scheme_json.get("launch_date") or "")),
        "registrar": _clean(str(scheme_json.get("registrar_agent") or "")),
        "fund_managers": manager_names,
        "manager_count": len(managers),
        "objective": _clean(str(scheme_json.get("description") or "")),
        "scheme_code": scheme_json.get("scheme_code"),
        "stamp_duty": _clean(str(scheme_json.get("stamp_duty") or "")),
        "portfolio_turnover": scheme_json.get("portfolio_turnover"),
    }


def _extract_sections(html: str) -> list[Section]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(
        ["script", "style", "svg", "noscript", "nav", "header", "footer", "aside", "form", "button"]
    ):
        tag.decompose()

    root = soup.find("main") or soup.body or soup
    raw_lines = root.get_text("\n").splitlines()

    cleaned: list[str] = []
    seen: set[str] = set()
    for line in raw_lines:
        text = _clean(line)
        if len(text) < 3 or text in seen:
            continue
        lowered = text.lower()
        if lowered.startswith(BOILERPLATE_PREFIXES):
            continue
        if re.fullmatch(r"[\d.,%₹\-+ ]+", text):
            continue
        seen.add(text)
        cleaned.append(text)

    headings = (
        "fund details",
        "investment objective",
        "fund management",
        "exit load, stamp duty and tax",
        "about hdfc",
        "about the fund",
        "scheme details",
        "fund house",
        "frequently asked questions",
        "faqs",
        "taxation",
        "returns and rankings",
        "holdings",
        "peer comparison",
        "similar funds",
    )

    sections: list[Section] = []
    current_title = "Overview"
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        text = _clean(" ".join(buffer))
        if text:
            sections.append(Section(title=current_title, text=text[:4000]))
        buffer = []

    for line in cleaned:
        lowered = line.lower().rstrip(":")
        is_heading = any(
            lowered == heading or lowered.startswith(heading + " ")
            for heading in headings
        )
        if is_heading:
            flush()
            current_title = line.rstrip(":")
            continue
        buffer.append(line)
    flush()

    # Drop performance/portfolio sections entirely.
    nav_markers = (
        "intraday", "etf screener", "stock screener", "option chain", "f&o",
        "demat account", "brokerage calculator", "swp calculator", "margin calculator",
        "mutual funds by groww", "track funds", "compare funds", "pricing",
        "switch to direct", "sip calculator",
    )
    filtered: list[Section] = []
    for section in sections:
        title = section.title.lower()
        if any(hint in title for hint in SKIP_SECTION_HINTS):
            continue
        if len(section.text) < 30:
            continue
        lowered_text = section.text.lower()
        if sum(1 for marker in nav_markers if marker in lowered_text) >= 3:
            continue
        filtered.append(section)
    return filtered


def _page_title(html: str, fallback: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    if h1:
        title = _clean(h1.get_text(" "))
        if title:
            return title
    if soup.title and soup.title.string:
        return _clean(soup.title.string.split("|")[0].split(" - ")[0])
    return fallback


def parse_page(page: CorpusPage, html: str, mode: str) -> SchemeDocument:
    fetched_at = date.today().isoformat()
    scheme_json = _extract_scheme_json(html, page)

    if page.kind == "amc":
        amc_schemes = _extract_amc_schemes(html)
        facts = {
            "fund_house": "HDFC Mutual Fund",
            "amc_key": page.key,
            "schemes_listed_on_page": len(amc_schemes),
            "scheme_names": ", ".join(item["scheme_name"] for item in amc_schemes),
            "covered_schemes": ", ".join(
                corpus.scheme for corpus in CORPUS if corpus.kind == "scheme"
            ),
            "source_note": "Groww AMC overview page for HDFC Mutual Fund.",
        }
        document = SchemeDocument(
            key=page.key,
            kind="amc",
            scheme=page.scheme,
            category=page.category,
            source_url=page.url,
            legacy_url=page.legacy_url,
            source_title=_page_title(html, "HDFC Mutual Fund — Groww"),
            fetched_at=fetched_at,
            facts=facts,
            sections=_extract_sections(html),
            amc_schemes=[{"scheme_name": item["scheme_name"]} for item in amc_schemes],
            fetch_mode=mode,
        )
        return document

    if not scheme_json:
        raise ValueError(f"Could not find embedded scheme data for {page.key}")

    managers = _extract_managers(scheme_json)
    facts = _scheme_facts(scheme_json, managers)
    sections = _extract_sections(html)

    # The embedded JSON has the authoritative description; prefer it for the
    # objective section if the visible page did not yield one.
    if not any("objective" in section.title.lower() for section in sections) and facts["objective"]:
        sections.insert(0, Section(title="Investment Objective", text=facts["objective"]))

    return SchemeDocument(
        key=page.key,
        kind="scheme",
        scheme=page.scheme,
        category=page.category,
        source_url=page.url,
        legacy_url=page.legacy_url,
        source_title=_page_title(html, page.scheme),
        fetched_at=fetched_at,
        facts=facts,
        managers=managers,
        sections=sections,
        fetch_mode=mode,
    )


def load_corpus(force: bool = False, allow_live: bool | None = None) -> list[SchemeDocument]:
    """Load and parse all five pages. Snapshot fallback keeps the demo alive."""
    documents: list[SchemeDocument] = []
    for page in CORPUS:
        html, mode = fetch_page(page, force=force)
        documents.append(parse_page(page, html, mode))
    return documents


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Phase 1 — load corpus pages")
    parser.add_argument("--force", action="store_true", help="re-fetch live pages")
    parser.add_argument("--dump", action="store_true", help="write parsed JSON to data/parsed/")
    args = parser.parse_args()

    started = time.time()
    documents = load_corpus(force=args.force)
    print(f"\nLoading complete: {len(documents)} pages in {time.time() - started:.2f}s\n")

    for document in documents:
        print(f"- {document.key}: {document.source_title} [{document.fetch_mode}]")
        print(f"  sections: {len(document.sections)}, managers: {len(document.managers)}")
        if document.kind == "scheme":
            facts = document.facts
            print(
                "  "
                f"expense={facts['expense_ratio']} | exit={facts['exit_load'][:50]} | "
                f"SIP={facts['min_sip']} | lock-in={facts['lock_in']} | risk={facts['risk']}"
            )
            print(f"  managers: {facts['fund_managers']}")

    if args.dump:
        SETTINGS.parsed_dir.mkdir(parents=True, exist_ok=True)
        for document in documents:
            payload = {
                "key": document.key,
                "kind": document.kind,
                "scheme": document.scheme,
                "category": document.category,
                "source_url": document.source_url,
                "legacy_url": document.legacy_url,
                "source_title": document.source_title,
                "fetched_at": document.fetched_at,
                "fetch_mode": document.fetch_mode,
                "facts": document.facts,
                "managers": [manager.__dict__ for manager in document.managers],
                "sections": [section.__dict__ for section in document.sections],
                "amc_schemes": document.amc_schemes,
            }
            out = SETTINGS.parsed_dir / f"{document.key}.json"
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nParsed JSON written to {SETTINGS.parsed_dir}")


if __name__ == "__main__":
    main()
