# How IClippEr is put together

This is a single-user tool that runs on one machine. The API only binds to 127.0.0.1, there are no accounts, and every file lives in a local folder. If I ever share it, that changes (see the end).

```
┌──────────────────────┐  /api/* (Next rewrite)   ┌──────────────────────────────────┐
│  apps/web            │ ───────────────────────▶ │  apps/api (FastAPI, 127.0.0.1)   │
│  Next.js 16, React 19│ ◀── JSON, 1 s polling ── │  projects, clips, uploads,       │
│  Tailwind, Radix     │ ── uploads (direct) ───▶ │  exports + an embedded worker    │
└──────────────────────┘                          └──────┬────────────────┬──────────┘
                                                         │                │
                                          ┌──────────────▼───┐   ┌────────▼──────────────┐
                                          │ SQLite (WAL)     │   │ storage/              │
                                          │ projects, clips, │   │ media/<hash>/         │
                                          │ jobs (the queue) │   │ renders/<project>/    │
                                          └──────────────────┘   │ music/, uploads/, tmp/│
                                                                 └───────────────────────┘
```

## Why these pieces

- **FastAPI instead of Next.js API routes.** Whisper, OpenCV and the rest of the media tooling are Python, so the backend is too. The web app just proxies `/api/*` to it.
- **A jobs table instead of Redis or Celery.** One machine, one worker. Jobs are claimed atomically, send heartbeats, and get requeued if the worker dies. Nothing extra to install.
- **SQLite.** Zero setup. `DATABASE_URL` can point at Postgres if that's ever needed. New columns are added on startup by a small migration in `core/db.py`, so an old database keeps working after an update.
- **faster-whisper** for transcription. Word-level timestamps are what everything else is built on.
- **Any of three LLMs** behind one `complete_json(system, prompt, schema)` call (`services/llm.py`): Gemini, Claude or Ollama. All of them return JSON that matches a schema.
- **FFmpeg + libass** for exports. Captions, watermark and progress bar are all one ASS subtitle file, so a single encode pass draws everything.

## Layout

```
apps/
├─ web/src/
│  ├─ app/(app)/          dashboard, import, projects, processing, results, studio, settings
│  ├─ components/app/     clip player, caption overlay, timeline, clip actions
│  ├─ components/ui/      buttons, inputs, tabs and other primitives
│  └─ lib/                API client + types, demo data, caption styles and fonts
└─ api/
   ├─ app/
   │  ├─ api/v1/          routes: system, uploads, projects, clips
   │  ├─ core/            config, database, storage paths, FFmpeg helpers
   │  ├─ services/        youtube, transcribe, signals, detect, llm, captions, reframe, render
   │  ├─ worker/          queue, pipeline, render jobs, the worker loop
   │  └─ assets/          bundled caption fonts (OFL) and the YuNet face model
   └─ tests/
```

## Processing a video

`worker/pipeline.py` runs these stages in order. Each one records when it's done, so a retry picks up where it failed instead of starting over. Media, transcripts and signals are cached per source (YouTube id or file hash), so importing the same video twice is almost instant.

1. **ingest**: move the upload into place or download it, then check it has audio and is between 30 seconds and `MAX_SOURCE_HOURS` long.
2. **prepare**: extract 16 kHz mono audio and grab a thumbnail.
3. **transcribe**: Whisper in 30-minute chunks, cut at the quietest point near each boundary so no word gets split.
4. **analyze**: loudness every half second, loud peaks, silences, words per minute and scene cuts over the whole video.
5. **detect**: the two AI passes.
   - Mining: the transcript goes out in 20-minute windows that overlap by 90 seconds, with loud lines marked `!` or `!!`. The prompt includes a playbook for the content type (gaming, podcast, comedy, education, reaction, storytelling; detected automatically unless you pick one).
   - Ranking: every candidate is scored together on hook, emotion, standalone, payoff, novelty and shareability. Boundaries snap to whole sentences. The final score is 85% the AI's rubric and 15% how loud and energetic the moment measured, and anything under `LLM_MIN_SCORE` is dropped.
6. **reframe**: nothing happens here anymore. Framing depends on each clip's trim and aspect ratio, so it's done at export.

## Exporting a clip

Exports are their own jobs (`kind="render"`) and they jump ahead of processing jobs in the queue, so a 30-second export doesn't wait behind a two-hour video being analyzed.

- **Reframe** (`services/reframe.py`): frames are sampled 5 times a second and faces are found with YuNet. Each face gets a "talking" score from how much its mouth area changes between samples, so the crop follows whoever is speaking instead of whoever has the biggest face. The camera holds still for small moves, pans gently when the subject drifts, and cuts when the shot switches to another person for longer than about 0.8 s. FFmpeg's `sendcmd` moves the crop window over time.
- **Captions** (`services/captions.py`): builds an ASS file that copies the browser preview: same style presets, same word grouping, same positions, same fonts (bundled in `assets/fonts`). If you change a style in `caption-styles.ts`, change it in `captions.py` too.
- **Audio**: volume, optional music from `storage/music`, then two-pass loudness normalization to -14 LUFS with a -1.5 dB true-peak ceiling, and tiny fades so cuts don't click.
- **Encoding**: NVENC when the GPU can do it, x264 (`veryfast`, CRF 20) otherwise.

Each export stores a hash of the edit state it was made from. Change anything in the studio and the export counts as outdated until you render it again.

## YouTube

Links are parsed and checked with the YouTube Data API (privacy, live status, region locks, duration), or with oEmbed when there's no key. Downloading is off by default because YouTube's terms only allow it for content you own or have permission to use, so the normal path is uploading your own copy and keeping the YouTube metadata. `YOUTUBE_MEDIA_FETCH_ENABLED=true` turns on direct downloads for your own videos.

## API

```
GET  /health  /system  /music
POST /sources/youtube/validate
POST /uploads                          multipart, streamed to disk with a sha256
POST /projects                         GET /projects, /projects/{id}, /projects/{id}/thumbnail
POST /projects/{id}/retry              DELETE /projects/{id}
POST /projects/{id}/render             export every clip that isn't up to date
GET  /projects/{id}/download.zip       all finished exports plus captions.txt
GET  /projects/{id}/clips?sort=        GET/PATCH /clips/{id}
POST /clips/{id}/regenerate            POST /clips/{id}/render[?force=true]
GET  /clips/{id}/preview               GET /clips/{id}/download
```

`apps/web/src/lib/api/types.ts` mirrors the response shapes.

## Still to do

- Emoji in exports (libass can't draw colour emoji; would need to render them as images and overlay them).
- Custom logo, intro and outro cards.
- Small per-clip preview files, so the studio doesn't stream the full source and odd formats still preview.
- Playwright tests for the web app.

## If it ever gets shared

Cookie sessions with Google sign-in, an `owner_id` on projects with every query scoped to it, an auth check in `proxy.ts`, and Stripe for plans with limits checked when jobs are queued. None of it is worth building for a tool only I use.
