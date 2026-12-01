"""Application configuration and the hard allow-list of corpus pages."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Windows consoles default to cp1252; the corpus contains ₹ and curly quotes.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001 - best effort only
            pass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class CorpusPage:
    key: str
    scheme: str
    short_name: str
    url: str
    legacy_url: str
    slug: str
    kind: str  # "amc" | "scheme"
    category: str
    aliases: tuple[str, ...] = field(default_factory=tuple)


# The brief lists /mutualfunds/... URLs; those return HTTP 404 today. These are
# the same Groww pages on their canonical /mutual-funds/ paths. The loader only
# ever touches these five URLs and never follows links found inside them.
CORPUS: tuple[CorpusPage, ...] = (
    CorpusPage(
        key="amc",
        scheme="HDFC Mutual Fund",
        short_name="HDFC Mutual Fund (AMC)",
        url="https://groww.in/mutual-funds/amc/hdfc-mutual-funds",
        legacy_url="https://groww.in/mutualfunds/amc/hdfc-mutual-funds",
        slug="hdfc-mutual-funds-amc",
        kind="amc",
        category="AMC overview",
        aliases=(
            "hdfc mutual fund",
            "hdfc mutual funds",
            "hdfc amc",
            "hdfc mf",
            "amc",
            "fund house",
            "mutual fund house",
        ),
    ),
    CorpusPage(
        key="hdfc-large-cap",
        scheme="HDFC Large Cap Fund Direct Growth",
        short_name="HDFC Large Cap Fund",
        url="https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
        legacy_url="https://groww.in/mutualfunds/hdfc-large-cap-funddirect-growth",
        slug="hdfc-large-cap-fund-direct-growth",
        kind="scheme",
        category="Large Cap",
        aliases=(
            "hdfc large cap",
            "hdfc largecap",
            "large cap",
            "largecap",
            "large cap fund",
            "hdfc large cap fund",
        ),
    ),
    CorpusPage(
        key="hdfc-flexi-cap",
        scheme="HDFC Flexi Cap Fund Direct Plan Growth",
        short_name="HDFC Flexi Cap Fund",
        url="https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth",
        legacy_url="https://groww.in/mutualfunds/hdfc-equity-fund-direct-growth",
        slug="hdfc-equity-fund-direct-growth",
        kind="scheme",
        category="Flexi Cap",
        aliases=(
            "hdfc flexi cap",
            "hdfc flexicap",
            "flexi cap",
            "flexicap",
            "hdfc equity fund",
            "hdfc equity",
            "equity fund",
        ),
    ),
    CorpusPage(
        key="hdfc-elss",
        scheme="HDFC ELSS Tax Saver Fund Direct Plan Growth",
        short_name="HDFC ELSS Tax Saver Fund",
        url="https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
        legacy_url="https://groww.in/mutualfunds/hdfc-elss-tax-saver-fund-direct-plan-growth",
        slug="hdfc-elss-tax-saver-fund-direct-plan-growth",
        kind="scheme",
        category="ELSS",
        aliases=(
            "hdfc elss",
            "elss",
            "tax saver",
            "taxsaver",
            "tax saving",
            "tax saving fund",
            "hdfc tax saver",
            "elss tax saver",
        ),
    ),
    CorpusPage(
        key="hdfc-mid-cap",
        scheme="HDFC Mid Cap Fund Direct Growth",
        short_name="HDFC Mid Cap Fund",
        url="https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
        legacy_url="https://groww.in/mutualfunds/hdfc-mid-cap-fund-direct-growth",
        slug="hdfc-mid-cap-fund-direct-growth",
        kind="scheme",
        category="Mid Cap",
        aliases=(
            "hdfc mid cap",
            "hdfc midcap",
            "mid cap",
            "midcap",
            "mid cap fund",
            "hdfc mid cap fund",
        ),
    ),
)

CORPUS_BY_KEY = {page.key: page for page in CORPUS}
SCHEME_PAGES = tuple(page for page in CORPUS if page.kind == "scheme")
ALLOWED_URLS = frozenset(page.url for page in CORPUS)


@dataclass(frozen=True)
class Settings:
    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    sources_dir: Path = BASE_DIR / "data" / "sources"
    parsed_dir: Path = BASE_DIR / "data" / "parsed"
    chroma_dir: Path = Path(os.getenv("CHROMA_DIR", str(BASE_DIR / "data" / "chroma")))
    models_dir: Path = Path(os.getenv("MODEL_CACHE_DIR", str(BASE_DIR / "data" / "models")))
    manifest_path: Path = BASE_DIR / "data" / "index_manifest.json"

    collection_name: str = os.getenv("CHROMA_COLLECTION", "groww_facts_v1")
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dim: int = 384

    groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
    # The brief names qwen/qwen3.8-27b. Groq's public catalog may expose a
    # different qwen tag, so this is fully env-configurable.
    groq_model: str = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
    groq_fallback_model: str = os.getenv("GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile").strip()
    llm_temperature: float = _env_float("LLM_TEMPERATURE", 0.1)
    llm_timeout: float = _env_float("LLM_TIMEOUT", 25.0)

    top_k: int = _env_int("TOP_K", 5)
    max_distance: float = _env_float("MAX_DISTANCE", 0.78)
    max_message_chars: int = _env_int("MAX_MESSAGE_CHARS", 500)
    allow_live_fetch: bool = _env_bool("ALLOW_LIVE_FETCH", True)
    fetch_timeout: float = _env_float("FETCH_TIMEOUT", 20.0)
    log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()

    version: str = "1.0.0"


SETTINGS = Settings()
for _path in (
    SETTINGS.data_dir,
    SETTINGS.sources_dir,
    SETTINGS.parsed_dir,
    SETTINGS.chroma_dir,
    SETTINGS.models_dir,
):
    _path.mkdir(parents=True, exist_ok=True)

# Make Chroma's ONNX MiniLM cache deterministic and inside the project.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
