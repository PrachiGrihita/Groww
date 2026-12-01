# Architecture — GrowwChatbot

**A facts-only RAG assistant for five official Groww pages (HDFC Mutual Fund).**

---

## 1. High-level view

```
┌─────────────────────────────────────────────────────────────────────┐
│                          Browser (Chat UI)                          │
│  web/index.html · styles.css · app.js                               │
│  welcome · examples · composer · citation card · pipeline trace     │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ POST /api/chat
┌───────────────────────────────▼─────────────────────────────────────┐
│                        FastAPI application                          │
│  app/api.py · app/main.py · app/models.py                           │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│                     Orchestrator: app/pipeline.py                   │
│                                                                     │
│  Phase 1 Loading ──► Phase 2 Chunking ──► Phase 3 Embedding         │
│        (offline index build — scripts/build_index.py)               │
│                                                                     │
│  Phase 5 Retrieval ──► Phase 6 Guards ──► Phase 7 Answer            │
│        (per request)                                                │
└───────┬──────────────────────┬──────────────────────┬───────────────┘
        │                      │                      │
┌───────▼────────┐   ┌─────────▼─────────┐   ┌────────▼──────────────┐
│ data/sources/  │   │ data/chroma/      │   │ Groq API              │
│ HTML snapshots │   │ ChromaDB          │   │ qwen model            │
│ (5 pages)      │   │ all-MiniLM-L6-v2  │   │ + extractive fallback │
└────────────────┘   └───────────────────┘   └───────────────────────┘
```

## 2. Explicit RAG stages

| Stage | Module | Responsibility | Key output |
|---|---|---|---|
| 1. Loading | `app/stages/loader.py` | Fetch the 5 allow-listed URLs (or read snapshots), extract structured scheme JSON + visible page sections, record provenance | `LoadedPage[]` |
| 2. Chunking | `app/stages/chunker.py` | Split into section-aware and structured fact chunks with metadata | `Chunk[]` |
| 3. Embedding | `app/stages/embedder.py` | Encode chunks with `all-MiniLM-L6-v2` (ONNX) | `float32[n, 384]` |
| 4. Vector store | `app/stages/vectorstore.py` | Persist embeddings + metadata in ChromaDB (cosine) | `data/chroma/` |
| 5. Retrieval | `app/stages/retriever.py` | Normalize query, detect scheme/intent (fuzzy), filter, top-k, dedupe, threshold | `RetrievedChunk[]` |
| 6. Guards | `app/stages/guards.py` | PII, advice, performance, scope checks | `GuardResult` |
| 7. Answer | `app/stages/answer.py` | Groq completion with strict prompt; extractive fallback; one citation; ≤3 sentences | `AnswerResult` |
| 8. API | `app/api.py` | HTTP contract, validation, static files | JSON |
| 9. UI | `web/*` | Chat experience, citation rendering, pipeline trace | HTML/CSS/JS |
| 10. Demo pass | `scripts/demo_pass.py` | Automated acceptance run | Report |

## 3. Corpus design

### Allow-list

Hard-coded in `app/config.py`; the loader refuses any URL not in this list. The user-supplied `/mutualfunds/...` URLs return 404, so the canonical `/mutual-funds/...` equivalents are used. Each record stores both if they differ.

| Key | Scheme | Canonical URL |
|---|---|---|
| `amc` | HDFC Mutual Fund (AMC overview) | `https://groww.in/mutual-funds/amc/hdfc-mutual-funds` |
| `hdfc-large-cap` | HDFC Large Cap Fund Direct Growth | `https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth` |
| `hdfc-flexi-cap` | HDFC Flexi Cap Fund Direct Plan Growth | `https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth` |
| `hdfc-elss` | HDFC ELSS Tax Saver Fund Direct Plan Growth | `https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth` |
| `hdfc-mid-cap` | HDFC Mid Cap Fund Direct Growth | `https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth` |

### Extraction strategy

1. **Primary — embedded JSON.** Groww pages ship a Next.js data blob containing scheme objects (`scheme_name`, `expense_ratio`, `exit_load`, `benchmark`, `min_sip_investment`, `fund_manager_details`, `aum`, `nav`, `riskometer`/category, `launch_date`, `description`). The loader recursively finds the object with the most scheme fields. This is stable and exact.
2. **Secondary — visible text sections.** BeautifulSoup removes scripts/styles/SVG, then splits headings (`h1–h4`, table rows, definition lists) into titled sections: Investment Objective, Fund Management, Exit Load & Tax, About the Fund, AMC overview, FAQs.
3. **Fallback — snapshot.** If live fetch fails, parse the committed HTML in `data/sources/`.

No internal links are followed; anchors are stripped to text.

## 4. Chunking strategy

Chosen: **hybrid structured-facts + section-aware + size-bounded splitting.**

- **Fact chunks:** one compact `key: value` block per scheme (a "fact card") — high-precision retrieval for numeric questions (expense ratio, exit load, SIP, lock-in, risk, benchmark, managers, AUM, launch date).
- **Section chunks:** narrative sections split on headings, then sentence-packed to 80–400 tokens with 15% overlap.
- **Manager chunk:** one chunk per scheme listing *all* managers with tenure, so the "all managers" requirement is satisfied.
- **AMC chunks:** fund-house overview and scheme list.
- **Statement chunk:** curated process guidance grounded in Groww's official in-app path, attributed to the AMC overview page (the corpus does not contain a dedicated help page; this is flagged in the chunk metadata as `chunk_type=process`).

Metadata per chunk:

```json
{
  "id": "hdfc-elss::facts::0",
  "text": "...",
  "scheme": "HDFC ELSS Tax Saver Fund Direct Plan Growth",
  "scheme_key": "hdfc-elss",
  "section": "Key facts",
  "chunk_type": "facts",
  "source_url": "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
  "source_title": "...",
  "fetched_at": "2026-12-01"
}
```

## 5. Embedding and vector store

- Model: `sentence-transformers/all-MiniLM-L6-v2`, executed through ChromaDB's ONNX `DefaultEmbeddingFunction` (same weights, no PyTorch dependency).
- Dimension: 384. Normalized embeddings. Distance: cosine.
- Collection: `groww_facts_v1`; rebuild is idempotent (`scripts/build_index.py --rebuild`).
- Chroma persists at `data/chroma/`. `CHROMA_DIR` env overrides (useful for `/tmp` on serverless).
- A manifest (`data/index_manifest.json`) records chunk count, model, build time, and source fetch dates.

## 6. Retrieval

```
question
  → normalize (lowercase, strip punctuation, expand common typos)
  → scheme detection (alias + token fuzzy match, difflib ratio ≥ 0.82)
  → intent detection (expense, exit load, sip, lock-in, risk, benchmark,
     manager, aum, launch, objective, statement, amc)
  → query rewrite: "<canonical scheme> <intent synonyms>"
  → Chroma query (where scheme_key == detected, else global), top_k=5
  → filter distance > 0.75, dedupe by text hash
  → return chunks + scores
```

**Typo/case handling (change request 20.2):** input is case-folded; scheme aliases include common misspellings; `difflib.SequenceMatcher` scores tokens against aliases; intent keywords use fuzzy matching (`expence` → `expense`, `lockin` → `lock-in`). If no scheme is detected but the intent is scheme-specific, the assistant asks which covered scheme, listing them.

## 7. Guardrails

Order matters: **PII → advice → performance → scope**.

| Guard | Examples | Response |
|---|---|---|
| PII | PAN `ABCDE1234F`, 12-digit Aadhaar, email, 10-digit phone, OTP, account number | Refuse; never echo; no storage |
| Advice | should I buy/sell/hold, best fund, portfolio, allocation, recommendation, prediction | Polite refusal + educational Groww link |
| Performance | returns, CAGR, XIRR, compare, outperform, NAV growth | Refuse calculation/comparison + scheme page link |
| Scope | unrelated topics, facts absent from corpus | "Not covered by these five pages" + AMC link |

All guards return a `GuardResult` with `blocked`, `type`, `message`, `source_url`, and `last_updated`.

## 8. Answer generation

- Groq `chat/completions`, temperature 0.1, max_tokens ~220.
- System prompt enforces: use only supplied context; no advice; no returns; ≤3 sentences; one citation; list all managers; say when unknown.
- Context is assembled from top chunks, each prefixed with its source title/URL.
- Post-processing: sentence clamp (≤3), citation validation against allow-list, append `Last updated from sources: <date>`.
- **Extractive fallback:** if `GROQ_API_KEY` is missing or the call fails, a deterministic formatter picks the matching fact line(s) from retrieved chunks, still producing a cited, ≤3-sentence answer. The response includes `llm_used: false`.

## 9. API contract

`POST /api/chat`

```json
{ "message": "Expense ratio of HDFC Large Cap Fund?" }
```

```json
{
  "answer": "The expense ratio of HDFC Large Cap Fund Direct Growth is 0.86%.",
  "source_url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
  "source_title": "HDFC Large Cap Fund Direct Growth",
  "last_updated": "2026-12-01",
  "refused": false,
  "refusal_type": null,
  "llm_used": true,
  "pipeline": {
    "loading": {"pages": 5, "mode": "snapshot", "ms": 0},
    "chunking": {"chunks": 42, "ms": 0},
    "embedding": {"model": "all-MiniLM-L6-v2", "dim": 384, "ms": 0},
    "retrieval": {"scheme": "hdfc-large-cap", "intent": "expense_ratio", "top_k": 3, "ms": 40},
    "guards": {"passed": true, "flags": []},
    "answer": {"llm_used": true, "ms": 900}
  }
}
```

`GET /api/health` → status, index present, chunk count, LLM configured, model names.
`GET /api/schemes` → scheme cards for UI.
`GET /` → UI.

## 10. Security and privacy

- Allow-list prevents SSRF/crawl drift.
- PII is detected before retrieval/LLM; messages are not persisted. Only the last N in-memory turns exist in the browser session (sessionStorage), and PII-blocked messages are not stored.
- No analytics, cookies, or external scripts beyond the app's own assets.
- API keys only in `.env` (git-ignored) or host env vars.
- CORS limited to same origin by default.

## 11. Deployment

- **Local:** `python -m uvicorn app.main:app --reload --port 8000`.
- **Docker:** included `Dockerfile`; bake the index at build time for fast cold starts.
- **Render/Railway/Fly:** recommended for the API (persistent process, enough memory for ONNX + Chroma).
- **Vercel:** supported for the static UI; the Python function is possible but constrained (read-only FS, 250 MB bundle, cold starts). See `DEPLOYMENT.md` for the exact workaround (bake Chroma into the repo, copy to `/tmp` at boot).
- **Env vars:** `GROQ_API_KEY`, `GROQ_MODEL`, `TOP_K`, `MAX_DISTANCE`, `CHROMA_DIR`, `CORPUS_DIR`, `ALLOW_LIVE_FETCH`.

## 12. Directory layout

```
GrowwChatbot/
├─ app/
│  ├─ main.py / api.py / pipeline.py / config.py / catalog.py / models.py
│  └─ stages/
│     ├─ loader.py  chunker.py  embedder.py
│     ├─ vectorstore.py  retriever.py  guards.py  answer.py
├─ scripts/build_index.py  demo_pass.py
├─ web/index.html  styles.css  app.js
├─ data/sources/*.html   data/chroma/   data/index_manifest.json
├─ tests/
├─ Problemstatement.txt  PRD.md  architecture.md  data/Implementation.md
├─ requirements.txt  .env.example  Dockerfile  vercel.json  README.md  DEPLOYMENT.md
```

## 13. Key design decisions

| Decision | Why |
|---|---|
| Structured JSON as primary extraction | Groww's rendered HTML is class-name-hashed; JSON is exact and stable |
| Hybrid chunking | Fact cards maximize numeric precision; section chunks preserve narrative context |
| ONNX MiniLM via Chroma | Satisfies the required model without a 2 GB PyTorch install |
| Extractive fallback | Demo never fails because of a missing/limited API key |
| Fuzzy scheme matching | Directly addresses change request 20.2 |
| All-manager extraction | Directly addresses change request 20.1 |
| Pipeline trace in API/UI | Makes every RAG stage visible, per the demo brief |
