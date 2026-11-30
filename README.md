# IClippEr

A personal AI tool that finds the most engaging moments in long videos and turns them into ranked, captioned short-form clips. It runs on your own machine, with no accounts, subscriptions or limits. See [ARCHITECTURE.md](ARCHITECTURE.md) for the system design and phase plan.

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Complete UI & dashboard | ✅ done |
| 2 | FastAPI backend, YouTube checks, uploads, job queue, media prep | ✅ done |
| 3 | Transcription + AI moment detection | ✅ done |
| 4 | FFmpeg clip rendering, reframing, exports | next |
| 5 | Studio ↔ backend, animated caption rendering | – |
| 6 | Tests, hardening, optimization | – |
| later | Accounts & subscriptions, only if shared | deferred |

## Run it

Two terminals, from the repo root.

**1. API** (Python 3.12):

```powershell
cd apps/api
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env          # optional: add YOUTUBE_API_KEY etc.
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

The API listens on `127.0.0.1` only. It stores the SQLite database, uploads and media in `apps/api/storage/`. The job worker runs inside the API process (set `EMBEDDED_WORKER=false` and run `python -m app.worker` to split it out).

FFmpeg: a system install on `PATH` is used if present, otherwise the copy bundled by `imageio-ffmpeg`.

**2. Web app** (Node 20+):

```powershell
cd apps/web
npm install
copy .env.example .env.local    # set NEXT_PUBLIC_API_MODE=live
npm run dev                     # http://localhost:3000
```

`NEXT_PUBLIC_API_MODE=demo` runs the UI on clearly labelled sample data with no backend.

Settings → Backend shows what's configured (FFmpeg, keys, worker).

## AI setup (Phase 3)

Clip picking needs one LLM. Set `LLM_PROVIDER` in `apps/api/.env`:

| Provider | Cost | Setup |
|---|---|---|
| `gemini` (default) | Free tier | `GEMINI_API_KEY` from [aistudio.google.com](https://aistudio.google.com) → Get API key |
| `anthropic` | Paid per use, best picks | `ANTHROPIC_API_KEY` from console.anthropic.com |
| `ollama` | Free, offline, weaker | Install Ollama, `ollama pull qwen3:4b` |

Transcription is always local and free (faster-whisper). On an NVIDIA GPU it uses `large-v3-turbo` (about 20× real time on an RTX 3050 Ti); otherwise `small` on the CPU. The model downloads once on first use.

## What works now

- **YouTube links**: validated and checked. With `YOUTUBE_API_KEY` that covers duration, privacy, live status and age/region restrictions. Without a key it confirms title and channel via oEmbed.
- **Importing a YouTube video**: by default you upload your copy of it, and the project keeps the YouTube title and thumbnail. Direct download (`YOUTUBE_MEDIA_FETCH_ENABLED=true`) is meant only for content you own or are licensed to use.
- **Uploads**: up to 8 GB, sent straight to the API. Identical files are detected, and their prepared media is reused.
- **Background pipeline**: import → probe → audio extraction (16 kHz WAV) → thumbnail, with live progress. Every stage is checkpointed, so a retry resumes where it stopped. Crashes are retried automatically, and stale jobs are requeued.
- **Transcription**: word-level timestamps, chunked so multi-hour audio stays light on memory, and cached per source.
- **Signals** across the whole video: loudness peaks, silences, speech rate, scene cuts.
- **AI moment detection**, in two passes. First, overlapping ~20-minute windows are mined with a category playbook (gaming, podcast, comedy, education, reaction or storytelling, auto-detected by default). Then all candidates are ranked together on hook, emotion, standalone, payoff, novelty and shareability. Cuts snap to whole sentences, and the score blends the AI rubric (85%) with measured energy (15%). Clips scoring under `LLM_MIN_SCORE` are dropped.
- **Results and studio** use real clips. The preview plays the source video with synced word-by-word captions. Edits save, and **Regenerate** asks the AI for a fresh cut of a moment.
- **Not yet** (Phase 4): rendered MP4 exports, ZIP, speaker-tracking reframe, per-clip preview files.

## Tests

```powershell
cd apps/api; .venv\Scripts\python -m pytest -q
cd apps/web; npm run lint; npx tsc --noEmit
```
