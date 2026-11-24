# Requirements

Everything the app needs to run locally. Core app = Node + MongoDB + MinIO;
AI features add Gemini keys and/or Ollama; voice adds the Kokoro container.

## 1. Runtime

| Requirement | Version | Notes |
|---|---|---|
| Node.js | ≥ 20 | `node -v` to check |
| npm | ≥ 10 | `npm install` in the repo root |
| Docker + Compose | any recent | for MinIO, RabbitMQ, Kokoro TTS |

## 2. Services

### MongoDB — REQUIRED (not in docker-compose)
Install MongoDB Community Server locally, or use a free Atlas cluster and set
`MONGODB_URI` in `.env` (default expected: `mongodb://localhost:27017/webtoonseries`).

### Docker services — `docker compose up -d`

| Service | Port | Required? | Purpose |
|---|---|---|---|
| `minio` | 9000 (API), 9001 (console) | **Yes** | All files: PDFs, page images, audio, covers |
| `kokoro-tts` | 8880 | For voice generation | OpenAI-compatible TTS (CPU). Set `KOKORO_URL` |
| `rabbitmq` | 5672, 15672 | Optional | Translate-job queue; jobs run synchronously without it |
| `redis` | 6379 | Unused | Present in compose, nothing consumes it |
| `suwayomi`, `flaresolverr` | 4567, 8191 | Optional/legacy | Standalone manga downloader — not used by the app |

MinIO credentials: `minioadmin` / `admin123` (`.env.example` matches compose).
Console: http://localhost:9001 — bucket `webtoon` is auto-created on first upload.

## 3. AI providers — at least ONE required for story/translate

### Option A: Gemini API keys (cloud)
- Create free keys at https://aistudio.google.com/apikey
- Add them in the app at **/settings → Gemini** (stored in MongoDB, never in `.env`).
- **Add multiple keys — rotation is automatic**: every request walks the key
  chain; when a key hits its quota (429) it is marked and demoted for 1 hour
  and the next key is tried. Invalid keys auto-disable. More keys = more
  combined daily quota. Model order is also configurable in /settings.

### Option B: Ollama (local, free, no quota)
- Install from https://ollama.com/download and start the daemon
  (`OLLAMA_URL`, default `http://localhost:11434`).
- Pull the default models (first in the chain is used first; missing models
  also auto-pull on demand — CPU pulls/generation have no timeout):

```bash
ollama pull llama3.2        # ~2 GB — primary text model
ollama pull qwen3:4b        # ~2.6 GB — fallback
ollama pull gemma3:4b       # ~3.3 GB — fallback
```

- The model chain is editable at **/settings → Ollama**. Pick whichever
  provider is active in the navbar toggle or /settings; the other acts as the
  automatic fallback.

## 4. Voice generation — Kokoro TTS
- Runs entirely in the `kokoro-tts` compose container (`KOKORO_URL`,
  default `http://localhost:8880`). First start downloads the model inside
  the image — give it time.
- Voices used by default: `af_heart` (English), `hf_alpha` (Hindi). Full list
  is fetched from the running server in the studio voice picker.

## 5. Environment

```bash
cp .env.example .env
```

Required to fill in: `MONGODB_URI`. Defaults work out of the box for MinIO,
`OLLAMA_URL`, `KOKORO_URL`. `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` only
matter for YouTube publishing.

## 6. Verify

```bash
npm run dev          # http://localhost:5000
```

Workflow: Series → upload chapter **PDF** → Studio → "Story from whole
chapter (AI)" → Translate to Hindi → Generate Voices (Kokoro) → Export MP4.
