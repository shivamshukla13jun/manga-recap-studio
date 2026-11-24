# Webtoon Studio & Reader

A webtoon → video production studio: upload a chapter **PDF**, let AI write a
cinematic story for every scene, generate Hindi + English voiceovers, and
export a narrated MP4 — all local except optional Gemini API.

Built with Next.js 15 App Router, TypeScript, Mongoose, and MinIO object storage.

## Features

- **Series & Chapter Management**: Create series, upload whole chapters as
  **PDF** (or CBZ). PDF pages render client-side with pdf.js and keep their
  embedded text — no OCR needed.
- **AI Story Generation**: One call over the *entire chapter* writes a
  cinematic voiceover story per scene — **Gemini reads the PDF visually**
  (works on scanned pages) or **Ollama** reads the embedded text. Per-scene
  and bulk rewrites also available in the Studio.
- **Gemini API key rotation**: Add multiple free keys at `/settings` — when a
  key hits its quota limit the app automatically rotates to the next key
  (limited keys cool down for 1h; invalid keys auto-disable). Ollama and
  Gemini model chains are also editable in settings.
- **Kokoro Voice Generation**: Local CPU TTS (docker service) synthesizes
  scene narration to WAV — English (`af_heart`) and Hindi (`hf_alpha`) by
  default, full voice list in the Studio picker.
- **Hindi Translation**: AI-powered EN→HI translation (colloquial spoken
  Hindi) via Ollama or Gemini, job-based with progress.
- **Video Studio**: Canvas2D compositor — camera presets (Ken Burns,
  slideshow, orbit…), per-frame & overlay FX, transitions, subtitles
  (EN + HI stacked), per-scene audio, MP4 export via WebCodecs/mediabunny.
- **YouTube Publisher & Monetization Tracker**: OAuth-connected channels,
  AI-generated SEO metadata, multi-channel publishing, YPP progress tracking.
- **Webtoon Reader**: Vertical scroll and single-page modes with zoom and
  reading progress.

## Requirements

See **[REQUIREMENTS.md](./REQUIREMENTS.md)** for the full list — Node ≥ 20,
MongoDB, `docker compose up -d` (MinIO, Kokoro TTS, optional RabbitMQ),
plus at least one AI provider.

### Ollama models to install

```bash
ollama pull llama3.2        # primary (default chain head)
ollama pull qwen3:4b        # fallback
ollama pull gemma3:4b       # fallback
```

Install Ollama from https://ollama.com/download. Missing models also
auto-pull on demand (no timeout on CPU). Chain order editable at `/settings`.

### Gemini keys

Create at https://aistudio.google.com/apikey and paste into **/settings →
Gemini**. Add several keys — quota rotation between them is automatic.
Nothing goes in `.env` for Gemini.

## Environment Variables

Copy `.env.example` to `.env` and configure:

```env
MONGODB_URI=mongodb://localhost:27017/webtoonseries

# MinIO object storage — PDFs, page images, audio, covers (served via /api/files/<key>)
MINIO_ENDPOINT=localhost
MINIO_PORT=9000
MINIO_USE_SSL=false
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=admin123
MINIO_BUCKET=webtoon

# Local AI + TTS sidecars (defaults work out of the box)
OLLAMA_URL=http://localhost:11434
KOKORO_URL=http://localhost:8880
RABBITMQ_URL=            # optional — translate jobs run sync without it

# YouTube publishing (optional) — Google Cloud OAuth with YouTube Data v3 + Analytics
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
```

## Workflow

1. `docker compose up -d` → `npm install` → `npm run dev` (port **5000**)
2. Create a series → upload chapter **PDF**
3. Open the chapter **Studio** → **"Story from whole chapter (AI)"**
4. Translate to Hindi → **Generate Voices** (Kokoro)
5. Adjust camera/FX/subtitles → **Export MP4**

## Commands

- `npm install` — install dependencies
- `npm run dev` — dev server (port 5000)
- `npm run build` / `npm start` — production build / server
- `npm run lint` — lint
- `npx tsc --noEmit -p .` — typecheck
