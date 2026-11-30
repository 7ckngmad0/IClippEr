"use client";

import { Pause, Play, Volume2, VolumeX } from "lucide-react";
import { useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { AspectRatio, Clip, ClipEditState } from "@/lib/api";
import { cn, formatTimestamp } from "@/lib/utils";
import { CaptionOverlay } from "./caption-overlay";

export interface ClipPlayerHandle {
  seek(sourceTime: number): void;
  play(): void;
  pause(): void;
}

const RATIO: Record<AspectRatio, number> = { "9:16": 9 / 16, "16:9": 16 / 9, "1:1": 1 };

/**
 * Plays the clip's preview proxy, looping over the trim range and overlaying
 * captions, progress bar and watermark as the export will render them.
 */
export function ClipPlayer({
  clip,
  edit,
  src,
  ref,
  onTime,
  className,
  controls = true,
  autoPlay = false,
  maxHeight,
}: {
  clip: Clip;
  edit: ClipEditState;
  src: string;
  ref?: React.Ref<ClipPlayerHandle>;
  onTime?: (sourceTime: number) => void;
  className?: string;
  controls?: boolean;
  autoPlay?: boolean;
  maxHeight?: string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const [time, setTime] = useState(edit.trimStart);
  const [playing, setPlaying] = useState(false);
  const [width, setWidth] = useState(360);
  const [error, setError] = useState(false);

  const toMedia = useCallback((t: number) => t - clip.previewBase, [clip.previewBase]);

  const seek = useCallback(
    (t: number) => {
      const v = video.current;
      if (!v) return;
      v.currentTime = Math.max(0, toMedia(t));
      setTime(t);
    },
    [toMedia],
  );

  useImperativeHandle(ref, () => ({ seek, play: () => video.current?.play(), pause: () => video.current?.pause() }), [seek]);

  // Track rendered width so captions scale like a 1080px-wide export.
  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Smooth time updates for word highlighting, plus loop within the trim range.
  useEffect(() => {
    let raf = 0;
    let last = -1;
    const tick = () => {
      const v = video.current;
      if (v && v.readyState > 0) {
        const t = v.currentTime + clip.previewBase;
        if (!v.paused && (t >= edit.trimEnd || t < edit.trimStart - 0.5)) {
          v.currentTime = toMedia(edit.trimStart);
        }
        if (Math.abs(t - last) > 0.01) {
          last = t;
          setTime(t);
          onTime?.(t);
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [clip.previewBase, edit.trimStart, edit.trimEnd, toMedia, onTime]);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    v.muted = edit.muted;
    v.volume = Math.min(1, edit.volume);
  }, [edit.muted, edit.volume]);

  const toggle = () => {
    const v = video.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => {});
    else v.pause();
  };

  const ratio = RATIO[edit.aspectRatio];
  const progress = (time - edit.trimStart) / Math.max(0.1, edit.trimEnd - edit.trimStart);

  return (
    <div className={cn("flex flex-col items-center gap-2", className)}>
      <div
        ref={frame}
        className="group relative w-full overflow-hidden rounded-xl bg-black ring-1 ring-border"
        style={{ aspectRatio: ratio, maxHeight, maxWidth: maxHeight ? `calc(${maxHeight} * ${ratio})` : undefined }}
      >
        <video
          ref={video}
          src={src}
          playsInline
          autoPlay={autoPlay}
          muted={autoPlay || edit.muted}
          preload="metadata"
          onLoadedMetadata={() => seek(edit.trimStart)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onError={() => setError(true)}
          onClick={toggle}
          className="absolute inset-0 size-full cursor-pointer"
          style={{
            objectFit: edit.aspectRatio === "16:9" ? "contain" : "cover",
            objectPosition: `${edit.cropX * 100}% 50%`,
          }}
        />
        <CaptionOverlay words={clip.words} time={time} edit={edit} scale={width / 1080} />
        {edit.watermark && (
          <span className="pointer-events-none absolute right-[4%] top-[3%] rounded bg-black/35 px-1.5 py-0.5 text-[10px] font-semibold text-white/80">IClippEr</span>
        )}
        {edit.progressBar && (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[1.2%] min-h-1 bg-white/20">
            <div className="h-full bg-primary" style={{ width: `${Math.max(0, Math.min(1, progress)) * 100}%` }} />
          </div>
        )}
        {error && (
          <div className="absolute inset-0 grid place-items-center bg-black/80 p-4 text-center text-xs text-white/70">Preview media couldn&apos;t be loaded.</div>
        )}
        {!playing && !error && (
          <button onClick={toggle} className="absolute inset-0 grid place-items-center bg-black/10 transition-colors hover:bg-black/20" aria-label="Play">
            <span className="grid size-12 place-items-center rounded-full bg-white/90 text-black shadow-xl">
              <Play className="ml-0.5 size-5 fill-current" />
            </span>
          </button>
        )}
      </div>
      {controls && (
        <div className="flex w-full items-center gap-2 text-xs text-muted">
          <button onClick={toggle} className="rounded-md p-1.5 hover:bg-surface-2 hover:text-foreground" aria-label={playing ? "Pause" : "Play"}>
            {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
          </button>
          <span className="font-mono tabular-nums">
            {formatTimestamp(Math.max(0, time - edit.trimStart))} / {formatTimestamp(edit.trimEnd - edit.trimStart)}
          </span>
          <span className="ml-auto">
            {edit.muted ? <VolumeX className="size-4" /> : <Volume2 className="size-4" />}
          </span>
        </div>
      )}
    </div>
  );
}
