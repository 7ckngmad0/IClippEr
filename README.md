# IClippEr

I got tired of scrubbing through hour-long streams and podcasts looking for the 30 seconds worth posting, so I built this. You give it a long video, it transcribes the whole thing, figures out which moments actually hold up on their own, and cuts them into vertical clips with captions burned in.

It runs on my own PC. No accounts, no watermark you didn't ask for, no "3 free exports per month".

## How it works

1. **Import** a video file, or a YouTube link to your own video.
2. **Transcribe** locally with Whisper. Every word gets a timestamp, which later drives the cuts and the word-by-word captions.
3. **Measure** the audio across the whole video: where it gets loud, where people pause, how fast they talk, where the scene changes.
4. **Pick moments** with an LLM in two passes. The first pass goes through the transcript in 20-minute windows and pulls out candidates. The second ranks all of them together on hook, emotion, payoff, whether it makes sense without context, and so on. Cuts get snapped to full sentences so nothing starts mid-word.
5. **Edit** in the studio if you want: trim, change the caption style, fix a misheard word, pick 9:16, 1:1 or 16:9.
6. **Export** to MP4. The crop follows whoever is talking, captions and the progress bar are burned in, and the audio is normalized to -14 LUFS (what TikTok, Shorts and Reels use). You can also grab everything at once as a ZIP.

## Quick start (Windows)

1. Install [Python 3.12](https://www.python.org/downloads/release/python-3120/) (tick "Add python.exe to PATH") and [Node.js](https://nodejs.org) (LTS).
2. Download this repo (Code → Download ZIP, then extract it) or `git clone` it.
3. Double-click `start.bat`. The first run installs everything (about 2 GB, can take 10–20 minutes) and asks for a free Gemini key from [aistudio.google.com](https://aistudio.google.com).

IClippEr opens in your browser. Keep the two windows it opens running while you use it, and double-click `start.bat` again next time. FFmpeg is included, so you don't need to install it.

## Setup

You need Python 3.12, Node 20+, and FFmpeg. If FFmpeg isn't on your PATH, the API falls back to the copy that comes with `imageio-ffmpeg`.

Run the API in one terminal:

```powershell
cd apps/api
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

And the web app in another:

```powershell
cd apps/web
npm install
copy .env.example .env.local
npm run dev
```

Then open http://localhost:3000. Set `NEXT_PUBLIC_API_MODE=live` in `.env.local` to use the real API; `demo` shows sample data so you can poke at the UI without the backend.

The API only listens on 127.0.0.1. Everything it stores (database, uploads, transcripts, exports) goes into `apps/api/storage/`.

## Picking the AI

Moment detection needs an LLM. Set `LLM_PROVIDER` in `apps/api/.env`:

- `gemini` is the default. The free tier is enough for personal use. Get a key at [aistudio.google.com](https://aistudio.google.com).
- `anthropic` costs money per video but gives the best picks. Key from console.anthropic.com.
- `ollama` runs fully offline (`ollama pull qwen3:4b`), but small models are noticeably worse at judging what's funny or interesting.

Transcription is always local. On an NVIDIA GPU it uses `large-v3-turbo`, which handles about 20 minutes of audio per minute on an RTX 3050 Ti. Without a GPU it falls back to `small` on the CPU. The model downloads the first time you use it.

Exports also use the GPU when they can (NVENC). If that doesn't work on your machine, it quietly switches to x264.

## Background music

Drop any MP3, M4A, WAV, OGG or FLAC files into `apps/api/storage/music/` and they show up in the studio's audio tab. They get mixed under the voice when you export. Only use tracks you have the rights to.

## YouTube

By default a YouTube link only pulls the title, thumbnail and some checks (privacy, live status, region locks), and you upload your own copy of the video. `YOUTUBE_MEDIA_FETCH_ENABLED=true` downloads it directly with yt-dlp. YouTube's terms only allow that for videos you own or have permission to use, so keep it to your own uploads.

A `YOUTUBE_API_KEY` is optional. Without one, only the title and channel get checked.

## Finishing a clip in Concat

IClippEr's editor covers trims, captions and framing. For anything past that (transitions, effects, extra titles, B-roll) there's an **Open in Concat** button in the studio. It hands the clip to [Concat](https://github.com/jub0t/Concat), a free desktop video editor, as a ready-made project:

- the source video, trimmed to the clip
- the face-tracking crop, as position keyframes you can tweak
- the captions as real Concat captions, with the word being said highlighted
- your voice volume and music track

Install Concat first. IClippEr looks for it in the usual install folders; if yours is somewhere else, set `CONCAT_PATH` in `apps/api/.env`. Projects are saved to `Videos/IClippEr` in your user folder (`CONCAT_PROJECTS_DIR` to change that), and Concat opens on the new project.

Export from Concat when you're done. Loudness normalization, the watermark and the progress bar only happen in IClippEr's own export, so use that one if you don't need anything Concat adds.

IClippEr talks to Concat through Concat's built-in MCP server (`concat --mcp`) and runs it as a separate program. None of Concat's code is in this repo.

## Tests

```powershell
cd apps/api; .venv\Scripts\python -m pytest -q
cd apps/web; npm run lint; npx tsc --noEmit
```

## Things that don't work yet

- Emojis show up in the studio preview but don't get burned into exports. libass can't draw colour emoji.
- No custom logo or intro/outro cards.
- The preview streams the original file, so a format your browser can't play (like HEVC in some browsers) won't preview, even though it still exports fine.

[ARCHITECTURE.md](ARCHITECTURE.md) has the longer explanation of how the pieces fit together.
