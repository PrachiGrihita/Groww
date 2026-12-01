# Implementation Plan — GrowwChatbot

Phase-by-phase build plan. Each phase is independently runnable and ends with a verification step. Based on `architecture.md` and `PRD.md`.

**Convention:** run all commands from the project root (`GrowwChatbot/`). On Windows use the project helper `.\run.ps1 <command>` or call the Python executable directly.

---

## Phase 0 — Project skeleton

**Goal:** a runnable, empty FastAPI app with config, folder layout, env template, and docs.

### Tasks
1. Create the directory layout:
   ```
   app/stages/, scripts/, web/, data/sources/, data/chroma/, tests/
   ```
2. `requirements.txt`:
   - fastapi, uvicorn[standard], chromadb, beautifulsoup4, requests, python-dotenv, groq, pydantic, pytest, httpx
3. `app/config.py` — load `.env`, expose paths, allow-listed corpus, model names, tunables.
4. `app/models.py` — Pydantic request/response models (`ChatRequest`, `ChatResponse`, `SourceRef`, `PipelineTrace`).
5. `app/main.py` — FastAPI app factory, static mount, router include.
6. `app/api.py` — stub `GET /api/health`, `GET /api/schemes`, `POST /api/chat`.
7. `.env.example`, `.gitignore`, `README.md`, `run.ps1`.
8. `Problemsstatement.txt` copied (done in Phase 0).
9. Create a virtual environment and install dependencies.

### Verify
```powershell
.\run.ps1 install
.\run.ps1 dev
# open http://localhost:8000/api/health → {"status":"ok", ...}
```

**Exit criteria:** server starts, health returns 200, folders exist, `.env.example` documented.

---

## Phase 1 — Loading

**Goal:** fetch and parse exactly the five allow-listed Groww pages into provenance-rich documents.

### Tasks
1. `app/config.py` — `CORPUS` list with `key`, `scheme`, `url`, `legacy_url`, `kind` (`amc` | `scheme`).
2. `app/stages/loader.py`:
   - `fetch_page(url)` — `requests.get` with browser UA, timeout, cache-busting off; save snapshot to `data/sources/<slug>.html`; refuse non-allow-listed URLs.
   - `load_cached(slug)` — read snapshot if live fetch disabled/failed.
   - `_extract_next_data(html)` — find the embedded JSON object with scheme fields (`scheme_name` + `expense_ratio`), via regex/JSON scan.
   - `_extract_sections(html)` — BeautifulSoup: drop script/style/svg/nav/footer; split on headings; normalize whitespace; strip links.
   - `_extract_managers(data)` — **all** entries in `fund_manager_details` with name, from-date, education, experience.
   - `parse_scheme(key, html)` → `SchemeDocument` (facts dict, managers list, sections list, title, fetched_at).
   - `parse_amc(key, html)` → `AmcDocument` (title, intro, scheme list, sections).
   - `load_corpus(allow_live=True)` → list of documents + stats.
3. Provenance: each document stores `source_url`, `source_title`, `fetched_at`, `legacy_url`.
4. CLI: `python -m app.stages.loader --dump` writes `data/parsed/<key>.json` for inspection.

### Verify
```powershell
.\run.ps1 load
```
Expected: 5 documents, each scheme has non-empty expense ratio, exit load, benchmark, SIP, managers (≥1), and 3+ sections.

**Exit criteria:** all five pages parse; ELSS lock-in = 3 years; managers list is complete; no internal links fetched.

---

## Phase 2 — Chunking

**Goal:** turn documents into retrieval-ready chunks with metadata.

### Tasks
1. `app/stages/chunker.py`:
   - `build_fact_chunk(doc)` — compact `Label: value` block per scheme (expense ratio, exit load, min SIP, min lumpsum, lock-in, risk, benchmark, category, launch date, AUM, NAV, managers, objective).
   - `build_manager_chunk(doc)` — all managers + tenure, one chunk.
   - `build_section_chunks(doc)` — sentence-pack sections into 80–400 tokens, 15% overlap, skip nav/boilerplate/ratings tables.
   - `build_amc_chunks(doc)` — overview, scheme list, facts.
   - `build_process_chunk()` — statement-download guidance (`chunk_type=process`), sourced to the AMC page.
   - `chunk_corpus(docs)` → `list[Chunk]`; assign stable ids `"{key}::{type}::{i}"`.
   - `validate_chunks()` — no empty text, no duplicate ids, every chunk has source URL.
2. Metadata: `scheme`, `scheme_key`, `section`, `chunk_type`, `source_url`, `source_title`, `fetched_at`.

### Verify
```powershell
.\run.ps1 chunk
```
Expected: ~30–60 chunks; fact chunk per scheme; manager chunk contains every manager; all have citations.

**Exit criteria:** chunk stats printed; validation passes; ≥1 chunk per required intent.

---

## Phase 3 — Embedding + vector store

**Goal:** embed chunks with `all-MiniLM-L6-v2` and persist in ChromaDB.

### Tasks
1. `app/stages/embedder.py`:
   - lazy singleton `get_embedder()` using Chroma's ONNX `DefaultEmbeddingFunction` (all-MiniLM-L6-v2, 384-d).
   - `embed_texts(texts)` → list[list[float]]; `embed_query(text)`.
   - cache model files under `data/models/` (`EMBED_CACHE_DIR`).
2. `app/stages/vectorstore.py`:
   - `get_client()` → `chromadb.PersistentClient(path=CHROMA_DIR)`.
   - `get_or_create_collection(name, embedding_function)`; cosine space.
   - `index_chunks(chunks, rebuild=False)` — upsert in batches, store metadata.
   - `collection_stats()`, `reset_collection()`.
3. `scripts/build_index.py`:
   - `--rebuild` resets; defaults to incremental.
   - Pipeline: load → chunk → embed → index → write `data/index_manifest.json` (counts, model, dim, built_at, sources).
   - Prints a stage banner for the demo.

### Verify
```powershell
.\run.ps1 index
.\run.ps1 health   # index_present=true, chunks>0
```
Expected manifest with model `all-MiniLM-L6-v2`, dim 384, 5 sources.

**Exit criteria:** Chroma collection populated; query returns the ELSS fact chunk for "ELSS lock-in".

---

## Phase 4 — Pipeline orchestration

**Goal:** a single `answer_question()` entry point that composes stages and emits a trace.

### Tasks
1. `app/pipeline.py`:
   - `Pipeline` singleton with lazy index check.
   - `answer_question(message, request_id)`:
     1. start timer;
     2. guards pre-check (PII/advice/performance/scope);
     3. retrieval (scheme + intent + chunks);
     4. guard on retrieval confidence (no-context fallback);
     5. answer generation;
     6. post-process citation + last-updated;
     7. build `PipelineTrace` with per-stage ms and counts.
   - `ensure_index()` — build from snapshots if Chroma is empty (first-run convenience).
2. `app/catalog.py`:
   - scheme aliases + intent keyword table + fuzzy matcher (`difflib`), typo dictionary.
   - used by both retrieval and guards.
3. Wire `POST /api/chat` to `answer_question`.
4. Request IDs, structured logging (no message bodies for PII safety).

### Verify
```powershell
.\run.ps1 ask "Expense ratio of HDFC Large Cap Fund?"
```
Expected: cited answer + trace with all stage timings.

**Exit criteria:** end-to-end works without the UI; every response contains `pipeline`.

---

## Phase 5 — Retrieval

**Goal:** accurate, typo-tolerant, scheme-filtered retrieval.

### Tasks
1. `app/stages/retriever.py`:
   - `normalize_query(text)` — case-fold, punctuation, expand typo map.
   - `detect_scheme(text)` — alias/token fuzzy match; returns `(scheme_key, score, candidates)`.
   - `detect_intent(text)` — keyword + fuzzy intent scoring; returns intent + expansions.
   - `build_search_query(...)` — canonical scheme + intent synonyms.
   - `retrieve(question, top_k=5)` — Chroma query with `where={"scheme_key": key}` when confident; else global; distance threshold; dedupe; attach scores.
   - `RetrievalResult` dataclass (scheme, intent, chunks, confidence).
2. Handle ambiguous scheme: return candidates for a clarifying answer.
3. Boost `chunk_type=facts` for numeric intents, `manager` for manager intent.

### Verify
```powershell
.\run.ps1 ask "expence ratio hdfc largecap"   # typo + lowercase
.\run.ps1 ask "ELSS lock in period"
.\run.ps1 ask "who are the fund managers of hdfc mid cap"
```
Expected: correct scheme/intent in trace; top chunk contains the asked fact.

**Exit criteria:** typo/case tests pass; wrong-scheme retrieval does not leak across funds when scheme is explicit.

---

## Phase 6 — Guards

**Goal:** safe refusals with citations, before any LLM call.

### Tasks
1. `app/stages/guards.py`:
   - `detect_pii(text)` — PAN, Aadhaar, email, phone, OTP, account number, IFSC; returns type only, never the value.
   - `is_advice(text)` — buy/sell/hold/should I/best/portfolio/allocation/recommend/predict/compare.
   - `is_performance(text)` — returns/CAGR/XIRR/NAV growth/outperform.
   - `is_in_scope(text, retrieval)` — greeting/meta vs unsupported topic.
   - `run_guards(text, retrieval)` → `GuardResult` in order PII → advice → performance → scope.
   - Refusal copy: polite, ≤2 sentences, one educational link (AMC or relevant scheme), last-updated.
2. PII must not be echoed, logged, or passed to retrieval/LLM.
3. Add tests covering each guard and false positives (e.g., "exit load" is not advice).

### Verify
```powershell
.\run.ps1 ask "Should I buy HDFC Mid Cap?"
.\run.ps1 ask "My PAN is ABCDE1234F"
.\run.ps1 ask "Which fund gives best returns?"
```
Expected: three distinct, polite refusals with links; trace shows guard type; no PII in response/logs.

**Exit criteria:** all guard tests pass; legitimate factual queries are not blocked.

---

## Phase 7 — Answer

**Goal:** grounded, cited, ≤3-sentence answers via Groq, with deterministic fallback.

### Tasks
1. `app/stages/answer.py`:
   - `build_context(chunks)` — labeled context blocks with source URLs.
   - `SYSTEM_PROMPT` — facts-only, no advice, no returns, use only context, ≤3 sentences, one citation, list **all** managers, say when unknown.
   - `call_groq(...)` — `groq.Groq` client, temperature 0.1, timeout, model from env.
   - `extractive_answer(...)` — deterministic fact-line selection when no key/failure.
   - `postprocess(...)` — clamp to 3 sentences, validate citation against allow-list, append `Last updated from sources: <date>`.
   - `generate_answer(question, retrieval)` → `AnswerResult` (`answer`, `source_url`, `source_title`, `last_updated`, `llm_used`).
2. Manager intent: ensure the full manager list is rendered.
3. No performance statements in output.
4. Tests for sentence clamp, citation validation, fallback mode.

### Verify
```powershell
.\run.ps1 index
.\run.ps1 ask "Who manages HDFC ELSS Tax Saver Fund?"
```
Expected (with key): natural answer naming all managers; (without key): extractive answer naming all managers. Both ≤3 sentences + citation + last-updated.

**Exit criteria:** Phase 7 acceptance tests 1–7, 11, 12 pass.

---

## Phase 8 — API

**Goal:** stable HTTP contract, validation, static hosting.

### Tasks
1. Finalize `app/api.py`:
   - `POST /api/chat` — validate message length (1–500 chars), strip control chars; 422 on bad input; rate-limit note.
   - `GET /api/health` — status, version, index stats, llm configured, model names.
   - `GET /api/schemes` — scheme cards (`key`, name, category, url).
   - `GET /api/example-questions` — 3 examples for the UI.
   - Exception handler → safe error JSON (no stack traces).
2. Mount `web/` at `/` with `StaticFiles(html=True)`; keep `/api/*` above the mount.
3. Add `Cache-Control: no-store` on chat responses.
4. CORS config for optional separate frontend.
5. OpenAPI docs at `/docs`.

### Verify
```powershell
curl http://localhost:8000/api/health
curl -X POST http://localhost:8000/api/chat -H "Content-Type: application/json" -d '{\"message\":\"Minimum SIP for HDFC Mid Cap?\"}'
```
Expected: schema-valid JSON, citation, trace.

**Exit criteria:** all endpoints documented; invalid input returns 422; UI is served at `/`.

---

## Phase 9 — Chat UI

**Goal:** beautiful, Groww-grade chat experience.

### Tasks
1. `web/index.html` — semantic layout: header (brand + facts-only pill), sidebar (covered schemes), main chat, footer composer, disclaimer.
2. `web/styles.css`:
   - Groww-inspired palette (`#00b386` accent, near-black text, soft grey surfaces), Inter/system font stack.
   - Centered 820px conversation column; messages above; sticky composer at bottom.
   - Welcome hero: "Ask anything factual about HDFC Mutual Fund schemes." + 3 example cards + "Facts-only. No investment advice."
   - Assistant message: answer text, citation card (favicon/ link icon, title, URL), last-updated, "How this answer was built" details.
   - Refusal styling (amber), PII warning (red), typing indicator, disabled send while loading.
   - Responsive breakpoints; focus-visible rings; reduced-motion support.
3. `web/app.js`:
   - fetch schemes + examples; render sidebar/chips.
   - send on click/Enter (Shift+Enter newline); optimistic user bubble; typing indicator.
   - render answer/citation/refusal; render pipeline trace; sessionStorage for non-PII history only.
   - PII hint under composer; clear chat; error toast.
   - No external CDN dependencies.
4. Accessibility: labels, aria-live for answers, keyboard nav, contrast.

### Verify
Open http://localhost:8000 — welcome line, exactly 3 examples, facts-only note, composer at bottom; ask each example; citations clickable; refusal and PII states look correct.

**Exit criteria:** visual QA on desktop + mobile widths; all UI states render; no console errors.

---

## Phase 10 — Demo pass

**Goal:** automated end-to-end acceptance run and deployment readiness.

### Tasks
1. `scripts/demo_pass.py`:
   - Starts against a running server (or uses FastAPI TestClient).
   - Runs 12 acceptance prompts covering all intents, typos, refusals, PII, managers, statement.
   - Asserts: HTTP 200, citation present, ≤3 sentences, last-updated present, expected keyword present, refusal flags correct.
   - Prints a table + pass/fail summary; exits non-zero on failure.
2. Unit tests (`tests/`): guards, catalog fuzzy match, chunker, answer post-processing.
3. `DEPLOYMENT.md` + `vercel.json` + `Dockerfile` + `.env.example`.
4. `README.md` quickstart, architecture summary, demo script, limitations.
5. Final check: no secrets committed, `.env` ignored, sources dated, docs consistent.

### Verify
```powershell
.\run.ps1 test
.\run.ps1 demo
```
Expected: pytest green; demo 12/12 pass; health shows index + LLM status.

**Exit criteria:** all acceptance tests pass; app testable at `http://localhost:8000`; deployment instructions complete.

---

## Phase summary

| Phase | Stage | Module(s) | Runnable artifact |
|---|---|---|---|
| 0 | Skeleton | config, models, main, api stub | `/api/health` |
| 1 | Loading | `stages/loader.py` | `data/parsed/*.json` |
| 2 | Chunking | `stages/chunker.py` | chunk stats |
| 3 | Embedding | `embedder.py`, `vectorstore.py`, `build_index.py` | `data/chroma/` |
| 4 | Orchestration | `pipeline.py`, `catalog.py` | `answer_question()` |
| 5 | Retrieval | `stages/retriever.py` | typo-tolerant retrieval |
| 6 | Guards | `stages/guards.py` | safe refusals |
| 7 | Answer | `stages/answer.py` | cited answers |
| 8 | API | `api.py` | JSON contract |
| 9 | UI | `web/*` | chat page |
| 10 | Demo | `demo_pass.py`, tests, deploy docs | green run |
