// Client-side YouTube URL parsing for instant feedback. The backend re-validates
// every URL and is the authority on whether a video can be processed.

const ID_RE = /^[A-Za-z0-9_-]{11}$/;
const HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtu.be",
  "www.youtube-nocookie.com",
]);

export function parseYouTubeId(input: string): string | null {
  const raw = input.trim();
  if (!raw) return null;
  let url: URL;
  try {
    url = new URL(raw.includes("://") ? raw : `https://${raw}`);
  } catch {
    return null;
  }
  if (!HOSTS.has(url.hostname)) return null;

  if (url.hostname === "youtu.be") {
    const id = url.pathname.slice(1).split("/")[0];
    return ID_RE.test(id) ? id : null;
  }
  const v = url.searchParams.get("v");
  if (v && ID_RE.test(v)) return v;

  const [, kind, id] = url.pathname.split("/");
  if (["shorts", "live", "embed", "v"].includes(kind) && id && ID_RE.test(id)) return id;
  return null;
}

export function youTubeThumbnail(id: string) {
  return `https://i.ytimg.com/vi/${id}/hqdefault.jpg`;
}
