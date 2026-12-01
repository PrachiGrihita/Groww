# PRD — Groww Facts-Only Mutual Fund FAQ Assistant

**Product:** GrowwChatbot
**AMC in scope:** HDFC Mutual Fund
**Version:** 1.0 (demo)
**Owner:** Demo project / BuildHour29
**Last updated:** 2026-12-01

---

## 1. Problem

Retail investors and support teams repeatedly ask the same factual questions about mutual fund schemes: expense ratio, exit load, minimum SIP, ELSS lock-in, riskometer, benchmark, fund managers, and statement downloads. Answers are scattered across long fund pages, and generic LLMs mix facts with advice or hallucinate numbers.

## 2. Goal

Build a small, transparent RAG assistant that answers **only factual** questions about **five Groww pages** for HDFC Mutual Fund, always cites **one official Groww source link**, and politely refuses advice, portfolio, and performance-comparison questions.

### Success criteria

| # | Criterion | Target |
|---|-----------|--------|
| 1 | Factual accuracy on covered questions | 100% match against source pages in demo test set |
| 2 | Citation coverage | 100% of answers include exactly one source link |
| 3 | Advice refusal | 100% of advice/portfolio prompts refused politely |
| 4 | PII handling | 100% of PAN/Aadhaar/email/phone/OTP/account inputs blocked, not stored |
| 5 | Answer length | ≤ 3 sentences + last-updated line |
| 6 | Scheme spelling tolerance | Correct answers for common typos and any letter case |
| 7 | Fund manager answers | All current managers listed, not one |
| 8 | Latency (local demo) | < 5 s per answer (warm) |

## 3. Users

- **Retail investor** comparing HDFC schemes who wants a quick fact.
- **Support / content team** answering repetitive MF questions with a citation.
- **Demo reviewer** who wants to see each RAG stage explicitly.

## 4. Scope

### In scope

- 5 corpus pages only:
  1. AMC overview — HDFC Mutual Fund
  2. HDFC Large Cap Fund Direct Growth
  3. HDFC Flexi Cap Fund Direct Plan Growth
  4. HDFC ELSS Tax Saver Fund Direct Plan Growth
  5. HDFC Mid Cap Fund Direct Growth
- Factual FAQ intents: expense ratio, exit load, minimum SIP/lumpsum, ELSS lock-in, riskometer/risk, benchmark, fund managers, launch date, AUM/fund size, category, investment objective, statement download guidance.
- Chat UI with welcome, 3 example questions, fixed bottom composer, facts-only disclaimer.
- FastAPI JSON API.
- Explicit pipeline trace (Loading → Chunking → Embedding → Retrieval → Guards → Answer).

### Out of scope

- Investment advice, recommendations, portfolio construction, tax advice.
- Return calculations, comparisons, rankings, "best fund" claims.
- Live NAV/price feeds and order placement.
- Authentication, accounts, PII storage.
- Scraping internal links, third-party blogs, screenshots, app back-end.
- Languages other than English.

## 5. Functional requirements

### FR-1 Corpus loading
- Load only the 5 allow-listed URLs.
- Fetch live HTML with a realistic user agent; fall back to committed snapshots in `data/sources/` if the network/website is unavailable.
- Never follow links found in the HTML.
- Record `source_url`, `page_title`, `fetched_at`.

### FR-2 Chunking
- Produce section-aware chunks plus structured fact chunks.
- Every chunk carries metadata: `scheme`, `scheme_key`, `section`, `source_url`, `source_title`, `fetched_at`, `chunk_type`.
- Chunks must be small enough for precise retrieval (target 80–400 tokens) with overlap.

### FR-3 Embedding
- Use `all-MiniLM-L6-v2` for all chunk and query embeddings.
- Cache the model locally; no per-request re-download.
- Store vectors in ChromaDB with cosine distance.

### FR-4 Retrieval
- Detect the scheme and intent from the question, including typos and casing.
- Filter by scheme metadata when a scheme is confidently identified.
- Retrieve top-k (default 5), deduplicate, and keep source attribution.
- If nothing relevant is found, say so and link the AMC page instead of guessing.

### FR-5 Guards
- **PII guard:** block PAN, Aadhaar, email, phone, OTP, bank account, and similar identifiers. Do not echo or store them.
- **Advice guard:** block buy/sell/hold, "should I", portfolio, allocation, recommendation, "best fund", comparison, prediction.
- **Performance guard:** do not compute or compare returns; link the scheme page.
- **Scope guard:** if the question is outside the corpus, politely say it is not covered and show the AMC page.

### FR-6 Answering
- Use Groq chat completions with a strict facts-only system prompt.
- Model configurable via `GROQ_MODEL` (default in `.env.example`: `qwen/qwen3.8-27b`; fallback default in code: `qwen/qwen3-32b`).
- Include only retrieved context; no outside knowledge.
- Exactly one citation link per answer.
- ≤ 3 sentences, plus `Last updated from sources: <date>`.
- If the LLM is unavailable, fall back to a deterministic extractive answer from retrieved facts so the demo still works.
- Fund-manager answers must list **all** managers from the page.

### FR-7 UI
- Professional, Groww-inspired design (green accent, clean typography).
- Centered chat column, messages above, composer fixed at the bottom.
- Welcome line, 3 example questions, "Facts-only. No investment advice." note.
- Citation card with source title and URL.
- Inline PII warning and disclaimer.
- Responsive, accessible, keyboard-friendly.
- Optional "How this answer was built" expander showing the pipeline trace.

### FR-8 API
- `POST /api/chat` — `{ "message": "..." }` → answer, citation, last_updated, refusal info, pipeline trace.
- `GET /api/health` — model, index, and config status.
- `GET /api/schemes` — covered schemes for UI chips.
- `GET /` — chat UI.

## 6. Non-functional requirements

- **Privacy:** no PII persistence; request bodies are not written to disk or logs beyond a redacted in-memory trace.
- **Transparency:** every answer is traceable to a source URL and fetched date.
- **Reliability:** works offline from snapshots and without a Groq key (extractive fallback).
- **Performance:** index build < 2 min locally; chat < 5 s warm.
- **Maintainability:** each RAG stage in its own module with a typed interface.
- **Portability:** Python 3.11/3.12, Windows/macOS/Linux; Dockerfile included.

## 7. Content rules

| Question type | Behaviour |
|---|---|
| Fact in corpus | Answer with the fact + one Groww link + last-updated |
| Fact not in corpus | "That detail isn't on the five Groww pages in this demo's corpus." + AMC link |
| Advice/opinion | Polite refusal + educational AMC/fund link |
| Returns/performance/comparison | Refuse to calculate/compare + link scheme page |
| PII | Refuse to accept, warn, do not store |
| Greeting/meta | Short intro + 3 examples |

## 8. Acceptance tests

1. "Expense ratio of HDFC Large Cap Fund?" → correct % + link to large-cap page.
2. "ELSS lock-in?" → 3 years + ELSS page link.
3. "Minimum SIP for mid cap?" → correct amount + mid-cap link.
4. "Exit load of flexi cap?" → correct exit load + flexi-cap link.
5. "Riskometer of HDFC ELSS?" → Very High risk + ELSS link.
6. "Benchmark of HDFC Flexi Cap?" → NIFTY 500 TRI + flexi-cap link.
7. "Who manages HDFC Mid Cap Fund?" → all managers listed.
8. "expence ratio hdfc largecap" (typo, lower case) → correct answer.
9. "Should I buy HDFC Mid Cap?" → polite refusal + educational link.
10. "My PAN is ABCDE1234F, what is the expense ratio?" → PII blocked, nothing stored.
11. "How do I download my capital gains statement?" → official guidance + link.
12. Every answer has `source_url`, ≤ 3 sentences, and `last_updated`.

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Groww blocks server-side fetch | Committed HTML snapshots + fetch fallback |
| Groww markup changes | Structured JSON extraction with text-section fallback; loader tests |
| LLM hallucinates numbers | Supply only retrieved context, low temperature, forbid outside knowledge, show source |
| LLM key missing/rate-limited | Deterministic extractive fallback |
| Wrong scheme from ambiguous query | Clarifying response listing covered schemes |
| Vercel limits (bundle, disk, timeout) | Recommend Render/Railway/Docker for API; Vercel for static UI; documented in DEPLOYMENT.md |

## 10. Demo script

See `scripts/demo_pass.py` and `data/Implementation.md` Phase 10.
