"use client";

import { ArrowRight, Link2, Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { parseYouTubeId } from "@/lib/youtube";
import { Button } from "@/components/ui/button";

/** Quick "paste a link" entry point that hands off to the import page. */
export function UrlInput() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!parseYouTubeId(url)) {
      setError("Paste a YouTube video link, e.g. youtube.com/watch?v=…");
      return;
    }
    router.push(`/import?url=${encodeURIComponent(url)}`);
  };

  return (
    <form onSubmit={submit} className="mx-auto w-full max-w-xl">
      <div className="glow flex flex-col gap-2 rounded-2xl border border-border bg-surface/80 p-2 backdrop-blur sm:flex-row sm:items-center">
        <div className="flex flex-1 items-center gap-2 px-2">
          <Link2 className="size-4 shrink-0 text-subtle" />
          <input
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
              setError(null);
            }}
            placeholder="Paste a YouTube link…"
            aria-label="YouTube video URL"
            aria-invalid={!!error}
            className="h-10 w-full bg-transparent text-sm outline-none placeholder:text-subtle"
          />
        </div>
        <Button type="submit" size="lg" className="sm:h-10">
          Get clips <ArrowRight />
        </Button>
      </div>
      <div className="mt-3 flex items-center justify-center gap-2 text-xs text-subtle">
        {error ? (
          <span className="text-danger">{error}</span>
        ) : (
          <>
            <Upload className="size-3.5" /> or{" "}
            <button type="button" onClick={() => router.push("/import?tab=upload")} className="text-muted underline-offset-4 hover:text-foreground hover:underline">
              upload a video file
            </button>
          </>
        )}
      </div>
    </form>
  );
}
