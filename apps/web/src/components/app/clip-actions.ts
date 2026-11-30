"use client";

import { toast } from "sonner";
import { api, ApiError, type Clip } from "@/lib/api";
import { useClipAction } from "@/lib/api/hooks";

function reportError(e: unknown) {
  toast.error(e instanceof ApiError ? e.message : "Something went wrong.");
}

/** Download a clip, starting a render first if no up-to-date export exists. */
export function useDownloadClip() {
  const render = useClipAction("render");
  return {
    pending: render.isPending,
    download(clip: Clip) {
      if (clip.renderStatus === "ready") {
        window.location.href = api.clipDownloadUrl(clip.id);
        return;
      }
      render.mutate(clip.id, {
        onSuccess: () => toast.success("Rendering started. The download will be ready shortly."),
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

export function downloadZip(projectId: string) {
  const url = api.projectZipUrl(projectId);
  if (!url) {
    toast.error("ZIP export runs on the processing backend, which arrives in a later phase. You're viewing demo data.");
    return;
  }
  window.location.href = url;
}

export async function copyText(text: string, label = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast.success(label);
  } catch {
    toast.error("Couldn't access the clipboard.");
  }
}
