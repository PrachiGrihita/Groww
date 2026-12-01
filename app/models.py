"""Pydantic API models and shared internal dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = value.replace("\x00", " ").strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class SourceRef(BaseModel):
    title: str
    url: str
    fetched_at: str | None = None


class ChatResponse(BaseModel):
    answer: str
    source_url: str
    source_title: str
    last_updated: str
    refused: bool = False
    refusal_type: Literal["pii", "advice", "performance", "scope", None] = None
    llm_used: bool = False
    request_id: str
    pipeline: dict[str, Any] = Field(default_factory=dict)


class SchemeCard(BaseModel):
    key: str
    name: str
    short_name: str
    category: str
    url: str
    kind: str


class HealthResponse(BaseModel):
    status: str
    version: str
    index_present: bool
    chunk_count: int
    embedding_model: str
    embedding_dim: int
    llm_configured: bool
    llm_model: str
    corpus_pages: int
    built_at: str | None = None


# ---------------------------------------------------------------------------
# Internal stage dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Section:
    title: str
    text: str


@dataclass
class Manager:
    name: str
    since: str | None = None
    education: str | None = None
    experience: str | None = None


@dataclass
class SchemeDocument:
    key: str
    kind: str
    scheme: str
    category: str
    source_url: str
    legacy_url: str
    source_title: str
    fetched_at: str
    facts: dict[str, Any] = field(default_factory=dict)
    managers: list[Manager] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    amc_schemes: list[dict[str, Any]] = field(default_factory=list)
    fetch_mode: str = "snapshot"


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict[str, Any]


@dataclass
class RetrievedChunk:
    id: str
    text: str
    metadata: dict[str, Any]
    distance: float
    score: float


@dataclass
class RetrievalResult:
    scheme_key: str | None
    scheme_name: str | None
    scheme_score: float
    intent: str
    intent_score: float
    chunks: list[RetrievedChunk]
    confidence: float
    query: str
    source_url: str
    source_title: str
    candidates: list[str] = field(default_factory=list)


@dataclass
class GuardResult:
    blocked: bool
    guard_type: str | None
    message: str
    source_url: str
    source_title: str
    flags: list[str] = field(default_factory=list)


@dataclass
class AnswerResult:
    answer: str
    source_url: str
    source_title: str
    last_updated: str
    llm_used: bool
    used_chunks: list[str] = field(default_factory=list)
