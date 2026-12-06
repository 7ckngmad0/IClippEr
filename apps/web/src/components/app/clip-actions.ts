"use client";

import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError, type Clip } from "@/lib/api";
import { useClipAction, useRenderAll } from "@/lib/api/hooks";

function reportError(e: unknown) {
  toast.error(e instanceof ApiError ? e.message : "Something went wrong.");
}

function startDownload(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export const isExporting = (c: Clip) => c.renderStatus === "queued" || c.renderStatus === "rendering";

/** Button text for a clip's export state. */
export function exportLabel(clip: Clip): string {
  switch (clip.renderStatus) {
    case "ready":
      return "Download";
    case "queued":
      return "Queued";
    case "rendering":
      return `Exporting ${Math.round(clip.renderProgress * 100)}%`;
    case "failed":
      return "Retry export";
    default:
      return "Export";
  }
}

/** Export a clip to MP4, or download it when an up-to-date export exists. */
export function useDownloadClip() {
  const render = useClipAction("render");
  return {
    pending: render.isPending,
    download(clip: Clip) {
      if (clip.renderStatus === "ready") {
        startDownload(api.clipDownloadUrl(clip.id));
        return;
      }
      if (isExporting(clip)) return;
      render.mutate(clip.id, {
        onSuccess: () => toast.success("Exporting. The button turns into Download when it's done."),
        onError: reportError,
      });
    },
  };
}

/** Text for the project-wide ZIP button. */
export function zipLabel(clips: Clip[]): string {
  const ready = clips.filter((c) => c.renderStatus === "ready").length;
  if (clips.length && ready === clips.length) return "Download all (ZIP)";
  if (clips.some(isExporting)) return `Exporting ${ready}/${clips.length}`;
  return "Export all";
}

/** Export every clip, then download them together as a ZIP. */
export function useDownloadAll() {
  const renderAll = useRenderAll();
  return {
    pending: renderAll.isPending,
    run(projectId: string, clips: Clip[]) {
      if (!clips.length) return;
      if (clips.every((c) => c.renderStatus === "ready")) {
        startDownload(api.projectZipUrl(projectId));
        return;
      }
      if (clips.some(isExporting)) {
        toast("Still exporting. The ZIP will be ready when every clip is done.");
        return;
      }
      renderAll.mutate(projectId, {
        onSuccess: (all) => {
          const todo = all.filter(isExporting).length;
          toast.success(`Exporting ${todo} clip${todo === 1 ? "" : "s"}. Download the ZIP once they're done.`);
        },
        onError: reportError,
      });
    },
  };
}

/** Rebuild a clip as a Concat project (trim, crop, captions, music) and open it there. */
export function useOpenInConcat() {
  const send = useMutation({ mutationFn: (id: string) => api.sendToConcat(id) });
  return {
    pending: send.isPending,
    open(clip: Clip) {
      send.mutate(clip.id, {
        onSuccess: (r) => {
          toast.success(r.opened ? "Opening in Concat" : "Concat project saved", {
            description: [r.projectPath, ...r.notes].join(" "),
            duration: 8000,
          });
        },
        onError: reportError,
      });
    },
  };
}

export function useRegenerateClip() {
  const regen = useClipAction("regenerate");
  return {
    pending: regen.isPending,
    regenerate(clip: Clip) {
      regen.mutate(clip.id, { onSuccess: () => toast.success("Clip regenerated"), onError: reportError });
    },
  };
}

export async function copyText(text: string, label = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast.success(label);
  } catch {
    toast.error("Couldn't access the clipboard.");
  }
}
