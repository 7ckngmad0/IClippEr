import {
  ApiError,
  type Clip,
  type ClipEditState,
  type ConcatHandoff,
  type ClipSort,
  type CreateProjectInput,
  type MusicTrack,
  type Project,
  type SystemStatus,
  type UploadResult,
  type YouTubeValidation,
} from "./types";

export interface ClipPatch extends Partial<Pick<Clip, "title" | "caption" | "hashtags">> {
  edit?: Partial<ClipEditState>;
}

export interface ApiClient {
  readonly mode: "live" | "demo";
  /** Backend capabilities (FFmpeg, API keys, worker). null in demo mode. */
  system(): Promise<SystemStatus | null>;
  validateYouTube(url: string): Promise<YouTubeValidation>;
  uploadFile(file: File, onProgress?: (fraction: number) => void): Promise<UploadResult>;

  createProject(input: CreateProjectInput): Promise<Project>;
  listProjects(): Promise<Project[]>;
  getProject(id: string): Promise<Project>;
  retryProject(id: string): Promise<Project>;
  deleteProject(id: string): Promise<void>;

  listClips(projectId: string, sort?: ClipSort): Promise<Clip[]>;
  getClip(id: string): Promise<Clip>;
  updateClip(id: string, patch: ClipPatch): Promise<Clip>;
  regenerateClip(id: string): Promise<Clip>;
  /** Queue an MP4 export. No-op when an up-to-date export exists, unless forced. */
  renderClip(id: string, force?: boolean): Promise<Clip>;
  /** Rebuild the clip as a Concat project and open it in Concat. */
  sendToConcat(id: string): Promise<ConcatHandoff>;
  /** Queue exports for every clip in the project that isn't up to date. */
  renderAll(projectId: string): Promise<Clip[]>;
  /** Background tracks found in the API's storage/music folder. */
  listMusic(): Promise<MusicTrack[]>;
  /** URL the browser can navigate to for a download (server sets Content-Disposition). */
  clipDownloadUrl(id: string): string;
  projectZipUrl(projectId: string): string;
  /** Preview proxy URL; media time = source time − clip.previewBase. */
  clipPreviewUrl(clip: Clip): string;
}

const BASE = "/api/v1";
// Uploads bypass the Next.js proxy and go straight to the local API.
const UPLOAD_URL = `${process.env.NEXT_PUBLIC_UPLOAD_ORIGIN ?? "http://127.0.0.1:8000"}/api/v1/uploads`;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  if (!res.ok) {
    let code = "http_error";
    let message = res.statusText;
    try {
      const body = await res.json();
      code = body.code ?? code;
      message = body.message ?? body.detail ?? message;
    } catch {}
    throw new ApiError(res.status, code, message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

/** Talks to the local FastAPI backend (Next rewrites /api/* to it). */
export const httpClient: ApiClient = {
  mode: "live",
  system: () => request("/system"),
  validateYouTube: (url) => request("/sources/youtube/validate", json({ url })),
  uploadFile: (file, onProgress) =>
    new Promise((resolve, reject) => {
      // XHR (not fetch) so we get upload progress events.
      const form = new FormData();
      form.append("file", file);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", UPLOAD_URL);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else {
          let message = "Upload failed";
          try {
            message = JSON.parse(xhr.responseText).message ?? message;
          } catch {}
          reject(new ApiError(xhr.status, "upload_failed", message));
        }
      };
      xhr.onerror = () => reject(new ApiError(0, "network", "Network error during upload"));
      xhr.send(form);
    }),

  createProject: (input) => request("/projects", json(input)),
  listProjects: () => request("/projects"),
  getProject: (id) => request(`/projects/${id}`),
  retryProject: (id) => request(`/projects/${id}/retry`, { method: "POST" }),
  deleteProject: (id) => request(`/projects/${id}`, { method: "DELETE" }),

  listClips: (projectId, sort = "score") => request(`/projects/${projectId}/clips?sort=${sort}`),
  getClip: (id) => request(`/clips/${id}`),
  updateClip: (id, patch) => request(`/clips/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  regenerateClip: (id) => request(`/clips/${id}/regenerate`, { method: "POST" }),
  renderClip: (id, force) => request(`/clips/${id}/render${force ? "?force=true" : ""}`, { method: "POST" }),
  sendToConcat: (id) => request(`/clips/${id}/concat`, { method: "POST" }),
  renderAll: (projectId) => request(`/projects/${projectId}/render`, { method: "POST" }),
  listMusic: () => request("/music"),
  clipDownloadUrl: (id) => `${BASE}/clips/${id}/download`,
  projectZipUrl: (projectId) => `${BASE}/projects/${projectId}/download.zip`,
  clipPreviewUrl: (clip) => `${BASE}/clips/${clip.id}/preview`,
};
