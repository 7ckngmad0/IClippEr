// PHASE 1 DEMO ADAPTER — lets the UI be exercised before the backend exists.
// Everything here is sample data stored in localStorage. Pipeline progress is
// simulated from elapsed time; rendering, regeneration and downloads are NOT
// simulated and raise `demo_unavailable`. Enabled by NEXT_PUBLIC_API_MODE=demo.

import { parseYouTubeId, youTubeThumbnail } from "../youtube";
import type { ApiClient } from "./client";
import {
  ApiError,
  type Clip,
  type ClipEditState,
  type ClipSort,
  type ClipTag,
  type ContentCategory,
  type PipelineStage,
  type Project,
  type ProjectSettings,
  type StageProgress,
  type Word,
} from "./types";

const KEY = "iclipper-demo-v2";
// Big Buck Bunny (CC-BY Blender Foundation), VP9 480p transcode on Wikimedia Commons.
const SAMPLE_VIDEO = "https://upload.wikimedia.org/wikipedia/commons/transcoded/c/c0/Big_Buck_Bunny_4K.webm/Big_Buck_Bunny_4K.webm.480p.vp9.webm";
const SAMPLE_DURATION = 630;
const PREVIEW_PAD = 12;

const STAGES: { stage: PipelineStage; seconds: number; detail: string }[] = [
  { stage: "ingest", seconds: 3, detail: "Fetching source & metadata" },
  { stage: "prepare", seconds: 3, detail: "Extracting audio and a thumbnail" },
  { stage: "transcribe", seconds: 8, detail: "Word-level speech-to-text" },
  { stage: "analyze", seconds: 5, detail: "Audio energy, scene cuts, faces" },
  { stage: "detect", seconds: 6, detail: "AI moment mining & ranking" },
  { stage: "reframe", seconds: 3, detail: "Speaker tracking crop paths" },
];
const PIPELINE_SECONDS = STAGES.reduce((a, s) => a + s.seconds, 0);

interface StoredProject extends Project {
  startedAt: number; // ms epoch of the (re)start of the simulated pipeline
  failAt?: PipelineStage; // seeded failure
  localPreviewUrl?: string; // object URL for an uploaded file (session only)
}

interface State {
  projects: StoredProject[];
  clips: Clip[];
}

const objectUrls = new Map<string, string>(); // uploadId -> object URL (this tab only)

// ---------- persistence ----------

function load(): State {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) return JSON.parse(raw) as State;
  } catch {}
  const seeded = seed();
  save(seeded);
  return seeded;
}

function save(state: State) {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {}
}

export function resetDemoData() {
  save(seed());
}

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms));
const uid = () => Math.random().toString(36).slice(2, 10);
const nowIso = () => new Date().toISOString();

function unavailable(feature: string): never {
  throw new ApiError(501, "demo_unavailable", `${feature} needs the local API. You're looking at demo data right now.`);
}

// ---------- deterministic helpers ----------

function rng(seed: number) {
  let s = seed % 2147483647 || 1;
  return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646;
}

function hash(str: string) {
  let h = 0;
  for (let i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) | 0;
  return Math.abs(h);
}

function wordsFor(text: string, start: number, end: number): Word[] {
  const tokens = text.split(/\s+/).filter(Boolean);
  const out: Word[] = [];
  const rate = 0.38; // seconds per word
  let t = start + 0.2;
  let i = 0;
  while (t + rate < end - 0.1) {
    const w = tokens[i % tokens.length];
    const dur = rate * (0.7 + (w.length % 5) * 0.12);
    out.push({ w, s: +t.toFixed(2), e: +Math.min(t + dur, end).toFixed(2) });
    t += dur + (/[.!?]$/.test(w) ? 0.35 : 0.04);
    i++;
  }
  return out;
}

function energyCurve(seed: number, peaks: number[]): number[] {
  const r = rng(seed);
  return Array.from({ length: 120 }, (_, i) => {
    const x = i / 119;
    const peak = peaks.reduce((acc, p) => acc + Math.exp(-((x - p) ** 2) / 0.0006), 0);
    return Math.min(1, 0.18 + r() * 0.22 + peak * 0.7);
  });
}

function defaultEdit(settings: ProjectSettings, start: number, end: number): ClipEditState {
  return {
    trimStart: start,
    trimEnd: end,
    aspectRatio: settings.aspectRatio,
    cropX: 0.5,
    autoReframe: true,
    captionStyleId: settings.captionStyleId,
    captionsEnabled: true,
    captionPosition: "bottom",
    captionSize: 64,
    captionColor: "#ffffff",
    highlightColor: "#facc15",
    fontFamily: "Montserrat",
    emojis: false,
    progressBar: false,
    watermark: false,
    volume: 1,
    muted: false,
    normalizeAudio: true,
    musicTrackId: null,
    musicVolume: 0.15,
    wordOverrides: {},
  };
}

type ClipSeed = [title: string, start: number, dur: number, score: number, tags: ClipTag[], hook: string, reason: string, description: string, hashtags: string[]];

function buildClips(project: StoredProject, seeds: ClipSeed[]): Clip[] {
  return seeds
    .map(([title, start, dur, score, tags, hook, reason, description, hashtags], idx) => {
      const r = rng(hash(project.id + idx));
      const end = start + dur;
      const jitter = () => Math.round(Math.max(40, Math.min(99, score + (r() - 0.5) * 22)));
      // Map the clip into the sample video so the demo preview has real media to play.
      const mediaStart = 15 + ((start * 7) % (SAMPLE_DURATION - dur - 2 * PREVIEW_PAD - 30));
      return {
        id: `${project.id}-c${idx}`,
        projectId: project.id,
        rank: 0,
        title,
        description,
        start,
        end,
        score,
        scores: { hook: jitter(), emotion: jitter(), standalone: jitter(), payoff: jitter(), novelty: jitter(), shareability: jitter() },
        reason,
        caption: `${hook} 👀`,
        hashtags,
        tags,
        hookLine: hook,
        words: wordsFor(hook + " " + description, start, end),
        edit: defaultEdit(project.settings, start, end),
        renderStatus: "none" as const,
        renderProgress: 0,
        downloadUrl: null,
        // media time = source time − previewBase, so clip.start lands on mediaStart.
        previewBase: start - mediaStart,
        previewDuration: mediaStart + dur + PREVIEW_PAD,
      } satisfies Clip;
    })
    .sort((a, b) => b.score - a.score)
    .map((c, i) => ({ ...c, rank: i + 1 }));
}

const GAMING: ClipSeed[] = [
  ["1v4 clutch with 3 HP — chat loses it", 6215, 42, 96, ["hype"], "No way. NO WAY. I'm on three HP and there's four of them.", "Peak audio energy of the stream (+18 dB over baseline), chat spike, and a complete setup → payoff arc in under a minute.", "Down to three HP, alone against a full squad, the streamer pulls off an impossible clutch while chat explodes.", ["#clutch", "#gaming", "#ranked", "#twitch"]],
  ["Rage quits… then immediately requeues", 9930, 31, 91, ["funny"], "I'm done. I'm actually done. Okay one more game.", "Strong comedic reversal with a clean 2-second hook; works without any prior context.", "After a brutal loss, a dramatic rage quit lasts all of four seconds.", ["#ragequit", "#gamingfails", "#streamer"]],
  ["The worst grenade throw in history", 2410, 24, 88, ["funny"], "Watch this, watch this. Perfect lineup. Oh no.", "Visual fail plus immediate self-aware reaction; laughter detected in voice channel.", "A confident lineup bounces straight back and takes out the whole team.", ["#fail", "#gaming", "#funny"]],
  ["Hitting Diamond live — genuine reaction", 11320, 55, 84, ["hype", "wholesome"], "Is that it? Is that Diamond? Chat, we did it.", "Emotional climax of the 3-hour arc; high standalone value as a milestone moment.", "Three hours of grinding pays off in a genuine, emotional rank-up moment.", ["#diamond", "#rankup", "#gaming"]],
  ["Why you should never peek this angle", 4870, 38, 76, ["educational"], "This is the one angle everyone peeks and it's always a trap.", "Clear, teachable explanation with on-screen demonstration; strong for tips audiences.", "A quick, practical breakdown of the most punished angle on the map.", ["#gamingtips", "#ranked", "#howto"]],
  ["Chat convinces him to play blindfolded", 7690, 47, 71, ["funny"], "Fine. FINE. If I win this round blindfolded you all owe me.", "Interactive chat moment with an unexpected outcome; slightly longer setup lowers hook score.", "A chat dare turns into a surprisingly successful blindfolded round.", ["#challenge", "#streamer", "#funny"]],
];

const PODCAST: ClipSeed[] = [
  ["\"Year two kills more startups than year one\"", 1342, 58, 94, ["insight", "controversial"], "Everyone's scared of year one. Year one isn't what kills you. Year two is.", "Contrarian opening line with a complete argument and payoff; high shareability for founder audiences.", "The guest argues that the real danger zone for startups is the second year — and explains why.", ["#startups", "#founder", "#business", "#podcast"]],
  ["The hiring mistake that cost him $2M", 3110, 49, 90, ["dramatic", "insight"], "I hired my best friend as CTO. It cost us two million dollars.", "Personal stakes plus a specific number in the first sentence; story resolves cleanly within the clip.", "A painfully honest story about mixing friendship and hiring.", ["#hiring", "#entrepreneur", "#startuplife"]],
  ["Host can't stop laughing at the pitch deck story", 2295, 36, 86, ["funny"], "We put a picture of a cat on slide two. They funded us.", "Sustained laughter from both speakers detected; light, highly shareable tone.", "An absurd fundraising anecdote that somehow worked.", ["#funny", "#pitchdeck", "#vc"]],
  ["The one metric investors actually care about", 4410, 44, 82, ["educational", "insight"], "Forget revenue. The only number they asked about was retention.", "Actionable advice with a clear takeaway; standalone without prior context.", "A concise explanation of why retention beats revenue in early-stage fundraising.", ["#investing", "#saas", "#growth"]],
  ["\"Hustle culture is a lie\" — heated exchange", 610, 52, 79, ["controversial"], "Respectfully, I think hustle culture is a lie we sell to twenty-year-olds.", "Disagreement between speakers raises energy; slightly needs context for the first seconds.", "Host and guest clash over whether 80-hour weeks are necessary.", ["#hustle", "#debate", "#worklife"]],
];

function seed(): State {
  const t = Date.now();
  const base: Omit<StoredProject, "id" | "title" | "durationSec" | "settings" | "createdAt" | "updatedAt" | "status" | "stages"> = {
    sourceType: "youtube",
    progress: 1,
    clipCount: 0,
    error: null,
    startedAt: 0,
  };
  const settings = (category: ContentCategory, n = 6): ProjectSettings => ({
    clipCount: n,
    clipDuration: 45,
    aspectRatio: "9:16",
    category,
    captionStyleId: "bold-pop",
    language: "auto",
  });
  const done = (): StageProgress[] => STAGES.map((s) => ({ stage: s.stage, status: "done", progress: 1 }));

  const gaming: StoredProject = {
    ...base,
    id: "demo-gaming",
    title: "Ranked grind to Diamond — 3 hour stream",
    channel: "NovaPlays",
    sourceUrl: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    thumbnailUrl: null,
    durationSec: 11540,
    status: "completed",
    stages: done(),
    settings: settings("auto"),
    detectedCategory: "gaming",
    createdAt: new Date(t - 3600e3 * 26).toISOString(),
    updatedAt: new Date(t - 3600e3 * 25).toISOString(),
  };
  const podcast: StoredProject = {
    ...base,
    id: "demo-podcast",
    title: "Founder Podcast #84 — Why most startups die in year two",
    channel: "The Founder Podcast",
    sourceUrl: null,
    sourceType: "upload",
    thumbnailUrl: null,
    durationSec: 5030,
    status: "completed",
    stages: done(),
    settings: settings("podcast", 5),
    detectedCategory: "podcast",
    createdAt: new Date(t - 3600e3 * 72).toISOString(),
    updatedAt: new Date(t - 3600e3 * 71).toISOString(),
  };
  const failed: StoredProject = {
    ...base,
    id: "demo-lecture",
    title: "Intro to Neural Networks — full lecture",
    channel: "Open Lectures",
    sourceUrl: "https://youtu.be/aircAruvnKk",
    thumbnailUrl: youTubeThumbnail("aircAruvnKk"),
    durationSec: 4120,
    status: "failed",
    progress: 0.34,
    stages: STAGES.map((s, i) => ({ stage: s.stage, status: i < 2 ? "done" : i === 2 ? "failed" : "pending", progress: i < 2 ? 1 : 0 })),
    error: { code: "transcription_timeout", message: "Transcription worker timed out after 3 attempts.", retryable: true },
    settings: settings("education", 5),
    detectedCategory: null,
    createdAt: new Date(t - 3600e3 * 5).toISOString(),
    updatedAt: new Date(t - 3600e3 * 5).toISOString(),
  };

  const gClips = buildClips(gaming, GAMING);
  const pClips = buildClips(podcast, PODCAST);
  finalize(gaming, gClips, "A high-energy ranked session with three distinct peaks: a mid-stream clutch, a late rage-quit reversal, and the final Diamond rank-up. Commentary is constant, so most moments stand alone with minimal context.", ["Clutch plays", "Self-deprecating humor", "Chat interaction", "Rank-up payoff"]);
  finalize(podcast, pClips, "Long-form founder interview. The strongest moments are contrarian claims backed by specific personal stories and numbers. Two segments of shared laughter make good lighter clips.", ["Startup survival", "Hiring", "Fundraising", "Work culture"]);

  return { projects: [gaming, podcast, failed], clips: [...gClips, ...pClips] };
}

function finalize(p: StoredProject, clips: Clip[], overview: string, keyThemes: string[]) {
  p.clipCount = clips.length;
  p.topScore = clips[0]?.score ?? null;
  p.summary = {
    overview,
    keyThemes,
    energyCurve: energyCurve(hash(p.id), clips.map((c) => c.start / p.durationSec)),
    highlights: clips.slice(0, 4).map((c) => ({ t: c.start, label: c.title })),
  };
}

const TEMPLATES: Record<Exclude<ContentCategory, "auto">, ClipSeed[]> = {
  gaming: GAMING,
  podcast: PODCAST,
  comedy: PODCAST.map((s) => [...s] as ClipSeed),
  education: GAMING.slice(4).concat(PODCAST.slice(3, 4)),
  reaction: GAMING.slice(0, 4),
  storytelling: PODCAST.slice(1, 3),
};

// ---------- simulated pipeline ----------

function advance(state: State, p: StoredProject): StoredProject {
  if (p.status === "completed" || p.status === "failed") return p;
  const elapsed = (Date.now() - p.startedAt) / 1000;
  let acc = 0;
  const stages: StageProgress[] = STAGES.map((s) => {
    const local = (elapsed - acc) / s.seconds;
    acc += s.seconds;
    const progress = Math.max(0, Math.min(1, local));
    return { stage: s.stage, status: progress >= 1 ? "done" : progress > 0 ? "running" : "pending", progress, detail: s.detail };
  });
  p.stages = stages;
  p.progress = Math.min(1, elapsed / PIPELINE_SECONDS);
  p.status = elapsed > 0 ? "processing" : "queued";
  p.updatedAt = nowIso();

  if (p.progress >= 1) {
    const category = p.settings.category === "auto" ? "gaming" : p.settings.category;
    const limit = p.settings.clipCount;
    const r = rng(hash(p.id));
    const templates = TEMPLATES[category];
    const seeds: ClipSeed[] = Array.from({ length: Math.min(limit, templates.length) }, (_, i) => {
      const s = [...templates[i]] as ClipSeed;
      // Spread candidates across the whole source rather than the first minutes.
      s[1] = Math.round(((i + 0.3 + r() * 0.4) / limit) * Math.max(60, p.durationSec - 100));
      s[2] = Math.min(s[2], p.settings.clipDuration + 10);
      return s;
    });
    const clips = buildClips(p, seeds);
    state.clips = state.clips.filter((c) => c.projectId !== p.id).concat(clips);
    p.status = "completed";
    p.detectedCategory = category;
    finalize(p, clips, `Demo analysis for a ${category} video. In live mode this summary is written by the AI after reading the full transcript and signal timeline.`, ["Demo data"]);
  }
  return p;
}

function sortClips(clips: Clip[], sort: ClipSort): Clip[] {
  const by = {
    score: (a: Clip, b: Clip) => b.score - a.score,
    entertaining: (a: Clip, b: Clip) => ent(b) - ent(a),
    educational: (a: Clip, b: Clip) => edu(b) - edu(a),
    shortest: (a: Clip, b: Clip) => a.end - a.start - (b.end - b.start),
    longest: (a: Clip, b: Clip) => b.end - b.start - (a.end - a.start),
  }[sort];
  return [...clips].sort(by);
}
const ent = (c: Clip) => c.score + (c.tags.some((t) => ["funny", "hype", "dramatic"].includes(t)) ? 30 : 0);
const edu = (c: Clip) => c.score + (c.tags.some((t) => ["educational", "insight"].includes(t)) ? 30 : 0);

function findProject(state: State, id: string): StoredProject {
  const p = state.projects.find((x) => x.id === id);
  if (!p) throw new ApiError(404, "not_found", "Project not found.");
  return p;
}

// ---------- client ----------

export const demoClient: ApiClient = {
  mode: "demo",
  async system() {
    return null;
  },

  async validateYouTube(url) {
    await delay(700);
    const id = parseYouTubeId(url);
    if (!id) throw new ApiError(422, "invalid_url", "That doesn't look like a YouTube video link.");
    return {
      videoId: id,
      title: `YouTube video ${id}`,
      channel: "Metadata via YouTube Data API in live mode",
      durationSec: 2400 + (hash(id) % 9000),
      thumbnailUrl: youTubeThumbnail(id),
      processable: true,
      mediaAccess: "fetch",
      reasons: ["Demo mode: title, duration and access checks are placeholders until the backend is connected."],
    };
  },

  async uploadFile(file, onProgress) {
    // No upload happens in demo mode; we keep a local object URL so the preview can play the file.
    const uploadId = uid();
    objectUrls.set(uploadId, URL.createObjectURL(file));
    onProgress?.(1);
    return { uploadId, fileName: file.name, size: file.size, duplicateOf: null };
  },

  async createProject(input) {
    await delay(400);
    const state = load();
    const isYt = input.source.type === "youtube";
    const ytId = isYt ? parseYouTubeId((input.source as { url: string }).url) : null;
    const p: StoredProject = {
      id: uid(),
      title: isYt ? `YouTube video ${ytId}` : (input.source as { fileName: string }).fileName.replace(/\.[^.]+$/, ""),
      sourceType: input.source.type,
      sourceUrl: isYt ? (input.source as { url: string }).url : null,
      thumbnailUrl: ytId ? youTubeThumbnail(ytId) : null,
      channel: null,
      durationSec: ytId ? 2400 + (hash(ytId) % 9000) : 1800,
      status: "queued",
      progress: 0,
      stages: STAGES.map((s) => ({ stage: s.stage, status: "pending", progress: 0 })),
      error: null,
      settings: input.settings,
      clipCount: 0,
      createdAt: nowIso(),
      updatedAt: nowIso(),
      startedAt: Date.now() + 1500,
      localPreviewUrl: input.source.type === "upload" ? objectUrls.get(input.source.uploadId) : undefined,
    };
    state.projects.unshift(p);
    save(state);
    return p;
  },
  async listProjects() {
    await delay(200);
    const state = load();
    state.projects.forEach((p) => advance(state, p));
    save(state);
    return state.projects;
  },
  async getProject(id) {
    await delay(120);
    const state = load();
    const p = advance(state, findProject(state, id));
    save(state);
    return p;
  },
  async retryProject(id) {
    await delay(300);
    const state = load();
    const p = findProject(state, id);
    Object.assign(p, { status: "queued", error: null, progress: 0, startedAt: Date.now() + 1000 });
    save(state);
    return p;
  },
  async deleteProject(id) {
    await delay(200);
    const state = load();
    state.projects = state.projects.filter((p) => p.id !== id);
    state.clips = state.clips.filter((c) => c.projectId !== id);
    save(state);
  },

  async listClips(projectId, sort = "score") {
    await delay(150);
    return sortClips(load().clips.filter((c) => c.projectId === projectId), sort);
  },
  async getClip(id) {
    await delay(100);
    const clip = load().clips.find((c) => c.id === id);
    if (!clip) throw new ApiError(404, "not_found", "Clip not found.");
    return clip;
  },
  async updateClip(id, patch) {
    await delay(150);
    const state = load();
    const clip = state.clips.find((c) => c.id === id);
    if (!clip) throw new ApiError(404, "not_found", "Clip not found.");
    const { edit, ...rest } = patch;
    Object.assign(clip, rest);
    if (edit) clip.edit = { ...clip.edit, ...edit };
    save(state);
    return clip;
  },
  async regenerateClip() {
    unavailable("Regenerating a clip with AI");
  },
  async renderClip() {
    unavailable("Exporting");
  },
  async renderAll() {
    unavailable("Exporting");
  },
  async sendToConcat() {
    unavailable("Opening a clip in Concat");
  },
  async listMusic() {
    return [];
  },
  clipDownloadUrl: () => "",
  projectZipUrl: () => "",
  clipPreviewUrl(clip) {
    const p = load().projects.find((x) => x.id === clip.projectId) as StoredProject | undefined;
    return p?.localPreviewUrl ?? SAMPLE_VIDEO;
  },
};
