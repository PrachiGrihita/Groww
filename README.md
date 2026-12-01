# GrowwChatbot

**Facts-only mutual fund FAQ assistant for five official Groww pages (HDFC Mutual Fund).**

Ask about expense ratio, exit load, minimum SIP, ELSS lock-in, riskometer, benchmark, fund managers, AUM, launch date, or statement downloads. Every answer is short, cited to one official Groww page, and ends with **Last updated from sources**. No advice. No PII. No performance claims.

---

## Why it exists

Retail investors and support teams ask the same factual questions repeatedly. Generic chatbots mix facts with opinions or invent numbers. This demo constrains the model to five allow-listed public pages and shows every RAG stage: **Loading → Chunking → Embedding → Retrieval → Guards → Answer**.

---

## Corpus (only these five pages)

> The brief's `/mutualfunds/...` URLs return HTTP 404 today. The same pages live on Groww's canonical `/mutual-funds/...` paths and those are what the app loads.

| # | Page | URL |
|---|---|---|
| 1 | HDFC Mutual Fund — AMC overview | <https://groww.in/mutual-funds/amc/hdfc-mutual-funds> |
| 2 | HDFC Large Cap Fund Direct Growth | <https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth> |
| 3 | HDFC Flexi Cap Fund Direct Plan Growth | <https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth> |
| 4 | HDFC ELSS Tax Saver Fund Direct Plan Growth | <https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth> |
| 5 | HDFC Mid Cap Fund Direct Growth | <https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth> |

The loader never follows links inside the pages. HTML snapshots are committed under `data/sources/` so the demo works even if Groww blocks server-side requests.

---

## Stack

| Layer | Choice |
|---|---|
| Loading | `requests` + BeautifulSoup + Groww's embedded scheme JSON |
| Chunking | Hybrid: structured fact card + all-managers card + section-aware overlap chunks |
| Embedding | `all-MiniLM-L6-v2` (384-d, Chroma ONNX implementation) |
| Vector DB | ChromaDB, cosine distance, persistent local store |
| Retrieval | Scheme/intent detection, typo repair, metadata filter, distance cutoff, boosts |
| LLM | Groq chat completions (`GROQ_MODEL`, default `qwen/qwen3.8-27b`) |
| Fallback | Deterministic extractive answerer (works with no API key) |
| API | FastAPI + Uvicorn |
| UI | Vanilla HTML/CSS/JS, no CDN or build step |

---

## Quickstart

### Windows (helper)

```powershell
cd GrowwChatbot
Copy-Item .env.example .env      # add GROQ_API_KEY (optional for extractive mode)
.\run.cmd install
.\run.cmd index                  # Loading → Chunking → Embedding → Chroma
.\run.cmd dev                    # http://localhost:8000
```

`run.cmd` works in both PowerShell and Command Prompt. If your policy blocks PowerShell scripts and you prefer `run.ps1`, use:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 dev
```

### macOS / Linux

```bash
cd GrowwChatbot
cp .env.example .env             # add GROQ_API_KEY
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/build_index.py --rebuild
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **<http://localhost:8000>**. API docs: **<http://localhost:8000/docs>**.

Get a Groq key at <https://console.groq.com/keys>. Without a key, the app still answers from the retrieved facts (the UI shows “extractive mode”).

### Helper commands

| Command | What it does |
|---|---|
| `.\run.cmd install` | Create `.venv` and install dependencies |
| `.\run.cmd load` | Phase 1 — fetch/parse the five pages, dump JSON to `data/parsed/` |
| `.\run.cmd chunk` | Phase 2 — print chunk stats and validation |
| `.\run.cmd index` | Phases 1–3 — rebuild Chroma from snapshots |
| `.\run.cmd dev` | Start the API + UI |
| `.\run.cmd ask "ELSS lock-in?"` | Ask from the terminal |
| `.\run.cmd test` | Run pytest |
| `.\run.cmd demo` | 14-case end-to-end acceptance pass |

---

## API

### `POST /api/chat`

```json
{ "message": "What is the expense ratio of HDFC Large Cap Fund?" }
```

```json
{
  "answer": "The expense ratio of HDFC Large Cap Fund Direct Growth is 0.99%.",
  "source_url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
  "source_title": "HDFC Large Cap Fund",
  "last_updated": "01 Dec 2026",
  "refused": false,
  "refusal_type": null,
  "llm_used": false,
  "request_id": "a1b2c3d4e5f6",
  "pipeline": {
    "loading": { "pages": 5, "mode": "snapshot", "cached": true },
    "chunking": { "strategy": "hybrid facts + section-aware + overlap", "chunks": 43 },
    "embedding": { "model": "all-MiniLM-L6-v2", "dim": 384, "vector_db": "ChromaDB" },
    "retrieval": { "scheme": "hdfc-large-cap", "intent": "expense_ratio", "confidence": 0.94 },
    "guards": { "passed": true, "flags": [] },
    "answer": { "llm_used": false }
  }
}
```

### Other endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Index, model, LLM status |
| GET | `/api/schemes` | Five covered pages for the sidebar |
| GET | `/api/example-questions` | Three starter questions |
| GET | `/docs` | OpenAPI UI |

---

## What the guards do

| Input | Behaviour |
|---|---|
| `Should I buy HDFC Mid Cap?` | Polite refusal + educational Groww link |
| `What returns did HDFC Large Cap give?` | No calculation/comparison + scheme link |
| `My PAN is ABCDE1234F` | Blocked before retrieval; value never echoed, logged, or stored |
| `What is the weather?` | Out-of-scope reply + AMC link |
| `expence ratio hdfc largecap` | Resolves to the correct scheme and fact |
| `Who manages HDFC ELSS?` | Lists **all** managers, not one |

PII checks cover PAN, Aadhaar, email, phone, OTP, IFSC, card, and account numbers. The browser also blocks obvious PII locally so it never leaves the device.

---

## Change requests addressed

| Request | Implementation |
|---|---|
| 20.1 — list every fund manager, not just one | Loader reads Groww's `fund_manager_details` array; a dedicated manager chunk + prompt rule + post-check ensure all names appear. |
| 20.2 — tolerate wrong spelling and any case | `app/catalog.py` normalises case/punctuation, expands common typos, and fuzzy-matches scheme aliases and intents (`difflib`, cutoff 0.84). Demo covers `expence ratio hdfc largecap` and uppercase input. |

---

## RAG stages in code

| Phase | Module | Output |
|---|---|---|
| 1 Loading | `app/stages/loader.py` | 5 parsed documents + provenance |
| 2 Chunking | `app/stages/chunker.py` | 43 chunks, validated |
| 3 Embedding + store | `embedder.py`, `vectorstore.py`, `scripts/build_index.py` | Chroma collection |
| 4 Orchestration | `app/pipeline.py` | `answer_question()` + trace |
| 5 Retrieval | `app/stages/retriever.py` | top-k cited chunks |
| 6 Guards | `app/stages/guards.py` | safe refusal or pass |
| 7 Answer | `app/stages/answer.py` | ≤3 sentences + one citation |
| 8 API | `app/api.py` | JSON + static UI |
| 9 UI | `web/` | chat experience |
| 10 Demo | `scripts/demo_pass.py`, `tests/` | 14/14 + 33 tests |

Planning docs: [`PRD.md`](PRD.md) · [`architecture.md`](architecture.md) · [`data/Implementation.md`](data/Implementation.md) · [`DEPLOYMENT.md`](DEPLOYMENT.md).

---

## Project layout

```
GrowwChatbot/
├─ app/
│  ├─ api.py · main.py · pipeline.py · config.py · catalog.py · models.py
│  └─ stages/
│     ├─ loader.py · chunker.py · embedder.py · vectorstore.py
│     └─ retriever.py · guards.py · answer.py
├─ scripts/
│  ├─ build_index.py · demo_pass.py
├─ web/ (index.html · styles.css · app.js)
├─ data/ (sources/ → 5 HTML snapshots; chroma/ generated)
├─ tests/ (guards · catalog · chunker · answer)
├─ PRD.md · architecture.md · data/Implementation.md
├─ requirements.txt · .env.example · run.cmd · run.ps1
├─ Dockerfile · vercel.json · DEPLOYMENT.md
```

---

## Test status

```text
pytest:    33 passed
demo:      14/14 passed (extractive mode; Groq adds natural phrasing)
health:    index=true, chunks=43, model=all-MiniLM-L6-v2
```

The demo asserts citation presence, ≤3 sentences, last-updated, correct facts, refusal types, and that PII is never echoed.

---

## Design notes and limitations

- **Statement downloads:** the five corpus pages do not contain a dedicated help article. The app returns a short Groww app process guide (`Profile → Reports/Statements → Capital gains`) and cites the official HDFC AMC page. This is flagged in the chunk metadata as `process`.
- **No performance:** returns/holdings/peer-comparison sections are skipped during loading, and the answer stage strips performance claims. Performance questions are refused with a scheme link.
- **Live fetch:** enabled by default during development; set `ALLOW_LIVE_FETCH=false` in production to use the committed snapshots.
- **Model tag:** Groq's public catalog may not expose `qwen/qwen3.8-27b`; the app automatically retries `GROQ_FALLBACK_MODEL`. Change `GROQ_MODEL` without touching code.
- **No PII storage:** messages are not written to disk or a database. The browser does not persist chat history. Only in-memory DOM state exists for the current tab.
- **One citation:** the API returns exactly one `source_url`; the UI renders it as a single source card.

---

## License / use

Demo project. Groww page content belongs to Groww; this app links to and summarises those public pages for factual Q&A only.
