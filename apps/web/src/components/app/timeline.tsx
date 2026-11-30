"use client";

import { useRef } from "react";
import type { Word } from "@/lib/api";
import { formatTimestamp } from "@/lib/utils";
import { Slider } from "@/components/ui/controls";

/**
 * Trim timeline over the clip's editable window: shows word blocks, AI-picked
 * boundaries, the trim range (two-thumb slider) and the playhead. Click to seek.
 */
export function Timeline({
  bounds,
  aiRange,
  trim,
  time,
  words,
  onTrim,
  onSeek,
}: {
  bounds: [number, number];
  aiRange: [number, number];
  trim: [number, number];
  time: number;
  words: Word[];
  onTrim: (range: [number, number]) => void;
  onSeek: (t: number) => void;
}) {
  const track = useRef<HTMLDivElement>(null);
  const [b0, b1] = bounds;
  const span = Math.max(0.1, b1 - b0);
  const pct = (t: number) => `${((Math.min(b1, Math.max(b0, t)) - b0) / span) * 100}%`;

  const seekFromEvent = (e: React.MouseEvent) => {
    const rect = track.current!.getBoundingClientRect();
    onSeek(b0 + ((e.clientX - rect.left) / rect.width) * span);
  };

  const ticks = Array.from({ length: 6 }, (_, i) => b0 + (span * i) / 5);

  return (
    <div className="select-none">
      <div className="mb-1 flex justify-between font-mono text-[10px] text-subtle">
        {ticks.map((t) => (
          <span key={t}>{formatTimestamp(t)}</span>
        ))}
      </div>
      <div ref={track} onClick={seekFromEvent} className="relative h-16 cursor-pointer overflow-hidden rounded-lg border border-border bg-surface-2">
        {/* outside-trim shading */}
        <div className="absolute inset-y-0 left-0 bg-black/40" style={{ width: pct(trim[0]) }} />
        <div className="absolute inset-y-0 right-0 bg-black/40" style={{ left: pct(trim[1]) }} />
        {/* AI-suggested range */}
        <div className="absolute inset-y-0 border-x border-dashed border-accent/60" style={{ left: pct(aiRange[0]), width: `calc(${pct(aiRange[1])} - ${pct(aiRange[0])})` }} />
        {/* words */}
        <div className="absolute inset-x-0 top-1/2 h-6 -translate-y-1/2">
          {words.map((w, i) => (
            <div
              key={i}
              className="absolute top-0 h-full rounded-[3px] bg-primary/35"
              style={{ left: pct(w.s), width: `max(2px, calc(${pct(w.e)} - ${pct(w.s)} - 1px))`, opacity: w.s >= trim[0] && w.e <= trim[1] ? 1 : 0.35 }}
              title={w.w}
            />
          ))}
        </div>
        {/* playhead */}
        <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-white shadow-[0_0_8px_white]" style={{ left: pct(time) }} />
      </div>
      <Slider
        className="mt-3"
        min={b0}
        max={b1}
        step={0.1}
        minStepsBetweenThumbs={30}
        value={trim}
        onValueChange={(v) => onTrim([v[0], v[1]])}
        aria-label="Trim range"
      />
      <div className="mt-2 flex items-center justify-between text-xs text-muted">
        <span className="font-mono">In {formatTimestamp(trim[0], true)}</span>
        <span>
          <span className="mr-1 inline-block h-2 w-3 border-x border-dashed border-accent align-middle" /> AI boundaries
        </span>
        <span className="font-mono">Out {formatTimestamp(trim[1], true)}</span>
      </div>
    </div>
  );
}
