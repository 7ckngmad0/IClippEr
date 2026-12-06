// API contract (v1). The FastAPI schemas in apps/api mirror these shapes.
// Single-user personal mode: no accounts, plans or usage limits.

export type ContentCategory =
  | "auto"
  | "gaming"
  | "podcast"
  | "comedy"
  | "education"
  | "reaction"
  | "storytelling";

export type AspectRatio = "9:16" | "16:9" | "1:1";

export interface ProjectSettings {
  clipCount: number;
  clipDuration: 15 | 30 | 45 | 60 | 90;
  aspectRatio: AspectRatio;
  category: ContentCategory;
  captionStyleId: string;
  language: string; // "auto" or BCP-47
}

export type SourceType = "youtube" | "upload";

export type ProjectStatus = "queued" | "processing" | "completed" | "failed";

export type PipelineStage =
  | "ingest"
  | "prepare"
  | "transcribe"
  | "analyze"
  | "detect"
  | "reframe"
  | "render";

export interface StageProgress {
  stage: PipelineStage;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  progress: number; // 0..1
  detail?: string;
}

export interface Project {
  id: string;
  title: string;
  sourceType: SourceType;
  sourceUrl?: string | null;
  thumbnailUrl?: string | null;
  channel?: string | null;
  durationSec: number;
  status: ProjectStatus;
  progress: number; // 0..1 overall
  stages: StageProgress[];
  error?: { code: string; message: string; retryable: boolean } | null;
  settings: ProjectSettings;
  detectedCategory?: ContentCategory | null;
  clipCount: number;
  topScore?: number | null;
  summary?: AnalysisSummary | null;
  createdAt: string;
  updatedAt: string;
}

export interface AnalysisSummary {
  overview: string;
  keyThemes: string[];
  energyCurve: number[]; // normalized 0..1 samples across the whole video
  highlights: { t: number; label: string }[];
}

export interface Word {
  w: string;
  s: number; // start (sec, relative to source)
  e: number; // end
  speaker?: string;
}

export interface ScoreBreakdown {
  hook: number;
  emotion: number;
  standalone: number;
  payoff: number;
  novelty: number;
  shareability: number;
}

export type ClipTag = "funny" | "educational" | "dramatic" | "hype" | "insight" | "controversial" | "wholesome";

export interface CropKeyframe {
  t: number; // sec, relative to clip start
  x: number; // 0..1 center of crop window
  y: number;
}

export interface ClipEditState {
  trimStart: number; // absolute source seconds
  trimEnd: number;
  aspectRatio: AspectRatio;
  cropX: number; // 0..1 manual override center (used when no track)
  autoReframe: boolean;
  captionStyleId: string;
  captionsEnabled: boolean;
  captionPosition: "top" | "middle" | "bottom";
  captionSize: number; // px at 1080 width
  captionColor: string;
  highlightColor: string;
  fontFamily: string;
  emojis: boolean;
  progressBar: boolean;
  watermark: boolean;
  volume: number; // 0..2
  muted: boolean;
  normalizeAudio: boolean;
  musicTrackId: string | null;
  musicVolume: number;
  wordOverrides: Record<number, string>; // index -> replacement text
}

export interface Clip {
  id: string;
  projectId: string;
  rank: number;
  title: string;
  description: string;
  start: number;
  end: number;
  score: number; // 0..100
  scores: ScoreBreakdown;
  reason: string;
  caption: string;
  hashtags: string[];
  tags: ClipTag[];
  hookLine: string;
  words: Word[];
  edit: ClipEditState;
  /** "ready" only while the exported MP4 still matches the current edits. */
  renderStatus: "none" | "queued" | "rendering" | "ready" | "failed";
  renderProgress: number; // 0..1 while rendering
  renderError?: string | null;
  downloadUrl?: string | null;
  /**
   * The preview media and where it starts in the source. Today the preview streams
   * the source itself (previewBase 0); trims are limited to this window.
   */
  previewBase: number;
  previewDuration: number;
}

export type ClipSort = "score" | "entertaining" | "educational" | "shortest" | "longest";

export interface YouTubeValidation {
  videoId: string;
  title: string;
  channel: string;
  durationSec: number;
  thumbnailUrl: string;
  processable: boolean;
  mediaAccess: "fetch" | "upload_required";
  reasons: string[];
}

export interface CreateProjectInput {
  source:
    | { type: "youtube"; url: string }
    // youtubeUrl: set when the upload is your copy of a YouTube video, to keep its metadata.
    | { type: "upload"; uploadId: string; fileName: string; youtubeUrl?: string };
  settings: ProjectSettings;
}

export interface UploadResult {
  uploadId: string;
  fileName: string;
  size: number;
  /** An existing project made from the identical file, if any. */
  duplicateOf?: string | null;
}

/** What POST /clips/:id/concat did. */
export interface ConcatHandoff {
  /** The Concat project folder on this PC. */
  projectPath: string;
  /** Whether Concat's window was asked to open it. */
  opened: boolean;
  reframe: "faces" | "manual" | "center" | "none";
  captions: number;
  /** Things that didn't carry over (loudness, watermark...). */
  notes: string[];
}

export interface SystemStatus {
  ffmpeg: string | null;
  ffmpegSource: "system" | "bundled" | "missing";
  youtubeApiKey: boolean;
  youtubeMediaFetch: boolean;
  anthropicApiKey: boolean;
  llmProvider: string;
  llmReady: boolean;
  llmLabel: string;
  whisperDevice: string;
  worker: "embedded" | "external";
  queuedJobs: number;
  dataDir: string;
  renderEncoder: string; // "h264_nvenc" | "libx264" | "none"
  captionBurnIn: boolean;
  faceTracking: boolean;
  musicDir: string;
}

export interface MusicTrack {
  id: string;
  name: string;
}

/** Error codes that mean "waiting on setup", not a real failure. Continue resumes the project. */
export const SETUP_ERROR_CODES = ["llm_not_configured"];

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}
