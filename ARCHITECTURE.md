# IClippEr — Architecture & Implementation Plan

AI platform that turns long-form video (YouTube, streams, podcasts, uploads) into
ranked, captioned, ready-to-post short clips.

> **Personal mode.** IClippEr currently runs as a single-user tool on your own
> machine. There are no accounts, subscriptions or usage limits, and the API
> listens on `127.0.0.1` only. Multi-user accounts and billing are deferred
> (see §7) until the core clipping works well.

## 1. System overview

```
┌────────────────────┐  /api/* (Next rewrite)  ┌──────────────────────────────────┐
│  apps/web          │ ──────────────────────▶ │  apps/api (FastAPI, 127.0.0.1)   │
│  Next.js 16 + React│ ◀── JSON, 1 s polling ─ │  projects, clips, uploads        │
│  Tailwind, Radix   │ ── uploads (direct) ──▶ │  + embedded worker thread        │
└────────────────────┘                         └───────┬───────────────┬──────────┘
                                                       │               │
                                        ┌──────────────▼───┐   ┌───────▼───────────────┐
                                        │ SQLite (WAL)     │   │ storage/              │
                                        │ projects, clips, │   │ uploads/, media/<hash>│
                                        │ jobs (the queue) │   │ source, audio, thumb  │
                                        └──────────────────┘   └───────────────────────┘
External: YouTube Data API v3 / oEmbed · yt-dlp (opt-in) · Anthropic Claude (Phase 3) ·
faster-whisper (Phase 3) · FFmpeg (system or bundled via imageio-ffmpeg)
```

### Why this stack
| Layer | Choice | Why |
|---|---|---|
| Frontend | Next.js 16 App Router, TypeScript, Tailwind v4, Radix (shadcn-style components), Framer Motion, TanStack Query | Requested stack. TanStack Query polls job progress every second while a project is active, which is plenty on localhost. |
| API | **FastAPI (Python)** instead of Next API routes | The media and AI tooling (faster-whisper, OpenCV/MediaPipe, librosa, PySceneDetect) is Python-native, so the API and worker share models and code. |
| Jobs | Database-backed queue (`jobs` table, atomic claim, heartbeats) and a worker thread or process | Expensive work never runs inside a request. No Redis to install; durable status, retries and stale-job recovery all live in the DB. Celery/Redis can replace it if this ever scales out. |
| DB | SQLite (WAL) via SQLAlchemy 2 | Zero setup for one machine. JSON columns hold stages, probe info and clip data. `DATABASE_URL` switches to Postgres. |
| Storage | Local filesystem behind a `Storage` interface (S3-compatible driver later) | Simple on one machine; the interface keeps a move to S3/R2 a config change. |
| STT | faster-whisper (word timestamps) by default; pluggable hosted provider | Word-level timing drives the cut points and the karaoke captions. |
| LLM | Pluggable: Gemini (free tier, default), Anthropic Claude, or local Ollama | Schema-constrained JSON from any of them through one `complete_json` interface; you can switch providers with `LLM_PROVIDER`. |
| Vision | MediaPipe face detection + tracking | Speaker-aware 9:16 reframing. |
| Rendering | FFmpeg; captions as ASS subtitles (`\k` karaoke tags) burned in | Accurate word-by-word highlighting, fonts and positioning in a single encode pass. |

## 2. Repository layout

```
IClippEr/
├─ ARCHITECTURE.md
├─ README.md
├─ .env.example                 # every key, with where to obtain it
├─ docker-compose.yml           # postgres, redis, minio (Phase 2)
├─ apps/
│  ├─ web/                      # Next.js frontend
│  │  └─ src/
│  │     ├─ app/
│  │     │  └─ (app)/           # dashboard, import, projects, processing, results, studio, settings
│  │     ├─ components/ui/      # design-system primitives
│  │     ├─ components/app/     # product components (clip card, timeline, caption preview…)
│  │     └─ lib/api/            # typed API client + contract types (+ Phase-1 demo adapter)
│  └─ api/                      # FastAPI + workers (Phase 2+)
│     └─ app/
│        ├─ api/v1/             # routers: sources, uploads, projects, clips, renders
│        ├─ core/               # config, security, db, storage
│        ├─ models/ schemas/
│        ├─ services/           # youtube, transcription, analysis, detection, render, captions
│        └─ workers/            # celery app + pipeline tasks
```

## 3. Processing pipeline (worker)

Each stage is idempotent and checkpointed, so a retry resumes from the last finished stage.

1. **Ingest**: validate the source, fetch metadata, store the media (see §4). Projects are deduped by `sha256(source)` (YouTube id or file hash), so cached transcripts and analysis are reused.
2. **Prepare**: FFmpeg probe, extract 16 kHz mono WAV, generate a proxy MP4 for preview.
3. **Transcribe**: word-level timestamps, speaker diarization where available, language detection.
4. **Signal analysis** over the *entire* video:
   - audio: RMS loudness envelope, spectral flux, pitch variance, laughter/cheer detection, silence map
   - visual: scene cuts (PySceneDetect), motion intensity, face presence and positions
   - text: speech rate, exclamations, questions, sentiment shifts
5. **Moment detection** (two-pass, category-aware):
   - *Pass A, candidate mining*: the transcript is chunked into overlapping windows (about 8 min, 1 min overlap) annotated with signal peaks. The LLM proposes candidates per window using a category playbook (gaming: fails, clutches, rage; podcast: hot takes, advice, revelations; …), so long videos are covered start to finish.
   - *Pass B, global ranking*: candidates are deduped, then the LLM scores each on hook strength, emotional intensity, standalone context, payoff, novelty and shareability (0–100, with rubric). The score is blended with the signal score and boundaries are snapped to sentence ends and silence gaps.
   - The output per clip has title, start/end, description, score, reason, caption and hashtags.
6. **Reframe**: face tracks are smoothed (Kalman/EMA) into a crop path for 9:16 and 1:1.
7. **Render**: FFmpeg crop path, ASS captions, progress bar, watermark, loudnorm (EBU R128), intro/outro, music bed.
8. **Publish**: upload renders and thumbnails, mark the job done, push the final progress event.

## 4. YouTube ingestion & compliance

- The URL is parsed and validated (watch, youtu.be, shorts, live, embed).
- Metadata comes from the **YouTube Data API v3** `videos.list`: title, duration, thumbnails, `status.privacyStatus`, `contentDetails.regionRestriction`, live status and license.
- Private, unavailable, age-restricted, live-in-progress and over-quota videos are rejected with a specific message.
- **Media access is not assumed.** YouTube's Terms of Service don't allow downloading content unless YouTube offers it or the rights holder authorizes it. IClippEr therefore offers:
  1. **Authorized upload** (primary path). The user uploads the source file, for example their own export from YouTube Studio. The UI pre-links the YouTube metadata.
  2. **Owner verification**. You connect your channel with Google OAuth, and fetch is allowed only when `video.channelId` matches your channel.
  3. **Manual fetch switch** (`YOUTUBE_MEDIA_FETCH_ENABLED`, off by default) for content you own or are licensed to use.

## 5. Data model (core)

`projects(source_type, source_ref, source_hash, title, duration, status, settings JSONB)` ·
`jobs(project, stage, status, progress, attempts, error)` · `transcripts(project, words JSONB, language)` ·
`analyses(project, signals JSONB, summary)` · `clips(project, start, end, title, description, score, scores JSONB, reason, caption, hashtags, category_tags, edit_state JSONB)` ·
`renders(clip, aspect, status, storage_key, settings_hash)`

Single-user: no owner columns yet. If accounts are added later, an `owner_id` column goes on `projects` and every query gets scoped by it.

## 6. API contract (v1, abridged)

```
POST /sources/youtube/validate      {url} → metadata + processable + reasons
POST /uploads                       multipart, streamed to disk + sha256 (direct from browser, CORS: localhost only)
GET  /system  /health               backend capabilities for Settings
POST /projects                      {source, settings} → project (enqueues job)
GET  /projects | /projects/{id}     GET /projects/{id}/thumbnail
POST /projects/{id}/retry           DELETE /projects/{id}
GET  /projects/{id}/clips?sort=     PATCH /clips/{id} (trim, crop, captions, style)
POST /clips/{id}/regenerate         POST /clips/{id}/render → render job
GET  /renders/{id}/download         GET /projects/{id}/download.zip
```
The TypeScript mirror of these types lives in `apps/web/src/lib/api/types.ts`.

## 7. Accounts & billing (deferred)

Not built while IClippEr is a personal tool. If it's ever shared, the plan is:
cookie-session auth (plus Google sign-in), an `owner_id` on every project, a
server-side auth check in `proxy.ts`, Stripe Checkout + webhooks for plans,
and limits enforced when jobs are queued and renders start.

## 8. Delivery phases

| Phase | Scope | Exit criteria |
|---|---|---|
| **1** ✅ | Full UI: dashboard, import, processing, results, studio, projects, settings. Typed API client with a clearly labelled demo adapter. | All pages navigable and responsive, `next build` passes. |
| **2** ✅ | FastAPI, SQLite, local storage; YouTube validation and metadata; uploads; DB job queue; ingest + prepare stages with checkpoints. | Paste URL or upload, then a project appears and the job runs. |
| **3** ✅ | Local Whisper transcription (GPU when available), signal analysis, two-pass LLM moment detection with pluggable provider (Gemini free tier default, Claude, Ollama). | Ranked clips with scores and reasons from a real video. |
| 4 | FFmpeg rendering: cuts, reframing, loudnorm, watermark, ZIP export. | Downloadable MP4s. |
| 5 | Studio wired to the backend: trim, crop path, caption editing, ASS animated caption styles, logo/intro/outro, re-render. | Edits are reflected in exports. |
| 6 | Test suites (pytest, Playwright), long-video runs, temp-file cleanup, performance. | End-to-end green on real videos. |
| later | Accounts, subscriptions and usage limits (§7), only if you decide to share it. | – |
