# Deploying GrowwChatbot

The app has two deployable pieces:

1. **Static chat UI** (`web/`) — ideal for **Vercel**.
2. **FastAPI + Chroma + all-MiniLM-L6-v2** — needs a process with ~1 GB RAM, a writable disk for the index, and more than Vercel's serverless limits. Use **Render / Railway / Fly.io / any Docker host**.

> **Recommendation:** Vercel hosts the UI, Render hosts the API, and Vercel rewrites `/api/*` to Render. This keeps the "Vercel deployment" requirement while respecting Chroma/ONNX constraints.

---

## 0. Pre-flight (local)

```powershell
cd GrowwChatbot
Copy-Item .env.example .env
# put your Groq key in .env
.\run.ps1 install
.\run.ps1 index
.\run.ps1 dev
# http://localhost:8000
```

Get a key at <https://console.groq.com/keys>. The model is controlled by `GROQ_MODEL`; the brief's `qwen/qwen3.8-27b` is the default and the code retries `GROQ_FALLBACK_MODEL` if that tag is unavailable. The app also works without a key using the deterministic extractive answerer.

Verify:

```powershell
curl http://localhost:8000/api/health
```

Expected: `"index_present": true`, `"chunk_count": 43`, `"embedding_model": "all-MiniLM-L6-v2"`.

---

## 1. Push to GitHub

```powershell
git init
git add .
git commit -m "GrowwChatbot: facts-only HDFC MF FAQ assistant"
git branch -M main
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

`.env`, `.venv/`, `data/chroma/`, `data/models/`, and `data/parsed/` are ignored. HTML snapshots in `data/sources/` **are** committed intentionally so the corpus works when Groww blocks server-side fetches.

---

## 2. Backend on Render (recommended)

### 2a. Docker deploy (most reliable)

1. Render → **New → Web Service** → connect the repo.
2. Runtime: **Docker**.
3. Dockerfile path: `Dockerfile`.
4. Instance: **Starter (512 MB minimum, 1 GB recommended)**.
5. Health check path: `/api/health`.
6. Environment variables:

| Key | Value |
|---|---|
| `GROQ_API_KEY` | your Groq key |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` (or a tag available in your Groq account) |
| `GROQ_FALLBACK_MODEL` | `llama-3.3-70b-versatile` |
| `TOP_K` | `5` |
| `MAX_DISTANCE` | `0.78` |
| `ALLOW_LIVE_FETCH` | `false` |
| `LLM_TEMPERATURE` | `0.1` |
| `LOG_LEVEL` | `INFO` |

The Dockerfile runs `python scripts/build_index.py --rebuild` at build time, so the image contains the five snapshots, the 43-chunk Chroma index, and the MiniLM ONNX model.

**Build command:** handled by Docker (equivalent to `pip install -r requirements.txt && python scripts/build_index.py --rebuild`).
**Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.

### 2b. Native Python deploy (no Docker)

- Runtime: Python 3.12
- Build command:
  ```bash
  pip install -r requirements.txt && python scripts/build_index.py --rebuild
  ```
- Start command:
  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port $PORT
  ```
- Add a persistent disk mounted at `/var/data` and set:
  - `CHROMA_DIR=/var/data/chroma`
  - `MODEL_CACHE_DIR=/var/data/models`
- If you skip the persistent disk, the app rebuilds the 43-chunk index on first request (about 10–15 s once the model is cached).

### 2c. Railway / Fly.io

- Railway: deploy from the repo; it detects the Dockerfile. Add the same env vars.
- Fly.io: `fly launch --dockerfile Dockerfile`, then `fly secrets set GROQ_API_KEY=...`.
- Any host that runs a container works; no external database is needed.

---

## 3. Frontend on Vercel

The included `vercel.json` treats `web/` as the static output and proxies `/api/*` to your backend.

1. Edit `vercel.json` and replace:
   ```
   https://REPLACE-WITH-YOUR-RENDER-APP.onrender.com
   ```
   with your actual Render URL (no trailing slash).
2. Commit and push.
3. Vercel → **Add New → Project** → import the repo.
4. Framework preset: **Other**.
5. Root directory: repository root.
6. Build command: leave **empty**.
7. Output directory: `web` (already set in `vercel.json`).
8. Deploy.

Vercel serves:

- `/` → `web/index.html`
- `/styles.css`, `/app.js` → static assets
- `/api/*` → rewritten to the Render API

No frontend env vars are required because the UI calls relative `/api` paths.

### If you prefer same-origin on a custom domain

Point `app.yourdomain.com` to Vercel and `api.yourdomain.com` to Render, then update the Vercel rewrite destination. CORS is already permissive for GET/POST so a direct cross-origin call also works.

---

## 4. All-in-one Vercel (not recommended)

Vercel's Python functions are technically able to run FastAPI, but this stack hits three hard limits:

| Limit | Impact |
|---|---|
| ~250 MB unzipped function bundle | `chromadb` + `onnxruntime` + the MiniLM model exceed it |
| Read-only filesystem | Chroma cannot persist; you would rebuild into `/tmp` on every cold start |
| Request duration / cold starts | Model download + index build adds 10–40 s and can time out |

If you still want to try, the shape is:

```text
api/index.py          # from app.main import app  (ASGI export)
requirements.txt      # runtime deps
vercel.json           # builds api/index.py with @vercel/python, includes app/ web/ data/
CHROMA_DIR=/tmp/chroma
MODEL_CACHE_DIR=/tmp/models
ALLOW_LIVE_FETCH=false
```

Expect cold-start failures on the free tier. The split deployment in sections 2–3 is the production-ready path.

---

## 5. Environment variable reference

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | empty | Enables Groq answers; empty = extractive fallback |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Primary chat model |
| `GROQ_FALLBACK_MODEL` | `llama-3.3-70b-versatile` | Retry if primary tag is unavailable |
| `LLM_TEMPERATURE` | `0.1` | Lower = more deterministic |
| `LLM_TIMEOUT` | `25` | Seconds |
| `TOP_K` | `5` | Retrieved chunks per answer |
| `MAX_DISTANCE` | `0.78` | Cosine distance cutoff |
| `ALLOW_LIVE_FETCH` | `true` | `false` forces committed snapshots (recommended in prod) |
| `FETCH_TIMEOUT` | `20` | Seconds |
| `CHROMA_DIR` | `./data/chroma` | Vector store path |
| `MODEL_CACHE_DIR` | `./data/models` | Embedding cache path |
| `MAX_MESSAGE_CHARS` | `500` | Input cap |
| `LOG_LEVEL` | `INFO` | Logging |

---

## 6. Post-deploy checks

```bash
curl https://<your-api>/api/health
curl -X POST https://<your-api>/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"ELSS lock-in?"}'
```

Expected: JSON with `answer`, `source_url`, `last_updated`, `pipeline`.

Then open the Vercel URL and ask the three example questions. Check:

- Citation card points to `groww.in`.
- "Last updated from sources" is present.
- "Should I buy...?" is refused.
- A PAN/email/phone is blocked without being echoed.

---

## 7. Operations notes

- **Refreshing the corpus:** `ALLOW_LIVE_FETCH=true` and `python scripts/build_index.py --rebuild`, or commit fresh snapshots and redeploy.
- **Changing the model:** update `GROQ_MODEL`; no code change. If the qwen tag returns 404, the fallback model is used automatically.
- **Rotating keys:** update the host env var; never commit `.env`.
- **Privacy:** no request bodies are persisted; the UI does not store chat history.
- **Cost:** Groq free tier is enough for a demo; Render free/starter hosts the API.
