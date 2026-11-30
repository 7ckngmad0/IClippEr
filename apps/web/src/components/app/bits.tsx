"use client";

import Link from "next/link";
import { AlertTriangle, CheckCircle2, Clock, FlaskConical, Loader2, Scissors } from "lucide-react";
import { API_MODE, type ContentCategory, type ProjectStatus } from "@/lib/api";
import { useSystem } from "@/lib/api/hooks";
import { cn, formatDuration, scoreTone } from "@/lib/utils";
import { Badge } from "@/components/ui/primitives";

export function Logo({ className, href = "/" }: { className?: string; href?: string }) {
  return (
    <Link href={href} className={cn("group flex items-center gap-2 font-semibold tracking-tight", className)}>
      <span className="grid size-7 place-items-center rounded-lg bg-gradient-to-br from-primary to-accent text-white shadow-[0_6px_20px_-6px_var(--primary)] transition-transform group-hover:rotate-[-8deg]">
        <Scissors className="size-4" />
      </span>
      <span>
        IClipp<span className="text-gradient">Er</span>
      </span>
    </Link>
  );
}

export function YouTubeIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={cn("size-4", className)} fill="currentColor" aria-hidden>
      <path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.6 12 3.6 12 3.6s-7.5 0-9.4.5A3 3 0 0 0 .5 6.2 31 31 0 0 0 0 12a31 31 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.5 9.4.5 9.4.5s7.5 0 9.4-.5a3 3 0 0 0 2.1-2.1A31 31 0 0 0 24 12a31 31 0 0 0-.5-5.8ZM9.6 15.6V8.4l6.3 3.6-6.3 3.6Z" />
    </svg>
  );
}

export function ScoreRing({ score, size = 44, className }: { score: number; size?: number; className?: string }) {
  const tone = scoreTone(score);
  const stroke = size > 50 ? 5 : 4;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const color = tone === "great" ? "var(--success)" : tone === "good" ? "var(--primary)" : "var(--warning)";
  return (
    <div className={cn("relative grid shrink-0 place-items-center", className)} style={{ width: size, height: size }} aria-label={`Engagement score ${score} of 100`}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--surface-3)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - score / 100)}
          className="transition-[stroke-dashoffset] duration-700"
        />
      </svg>
      <span className="absolute font-mono font-semibold tabular-nums" style={{ fontSize: size * 0.32 }}>
        {score}
      </span>
    </div>
  );
}

const GRADIENTS = [
  "from-violet-600/70 via-fuchsia-500/40 to-cyan-400/40",
  "from-cyan-500/60 via-sky-600/40 to-indigo-700/60",
  "from-amber-500/60 via-rose-500/40 to-violet-700/60",
  "from-emerald-500/50 via-teal-600/40 to-slate-800/70",
];

export function VideoThumb({
  src,
  title,
  durationSec,
  className,
  children,
}: {
  src?: string | null;
  title: string;
  durationSec?: number;
  className?: string;
  children?: React.ReactNode;
}) {
  const g = GRADIENTS[[...title].reduce((a, ch) => a + ch.charCodeAt(0), 0) % GRADIENTS.length];
  return (
    <div className={cn("relative overflow-hidden rounded-xl bg-surface-3", className)}>
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- remote thumbnails from arbitrary CDNs
        <img src={src} alt="" className="absolute inset-0 size-full object-cover" loading="lazy" />
      ) : (
        <div className={cn("absolute inset-0 bg-gradient-to-br", g)}>
          <div className="absolute inset-0 bg-grid opacity-30" />
          <span className="absolute bottom-2 left-3 right-12 line-clamp-2 text-xs font-semibold text-white/90">{title}</span>
        </div>
      )}
      {durationSec != null && (
        <span className="absolute bottom-2 right-2 rounded bg-black/70 px-1.5 py-0.5 font-mono text-[10px] text-white">{formatDuration(durationSec)}</span>
      )}
      {children}
    </div>
  );
}

export function StatusBadge({ status, errorCode }: { status: ProjectStatus; errorCode?: string }) {
  if (status === "failed" && errorCode === "not_implemented")
    return (
      <Badge tone="accent">
        <CheckCircle2 /> Imported
      </Badge>
    );
  if (status === "failed" && errorCode === "llm_not_configured")
    return (
      <Badge tone="warning">
        <AlertTriangle /> Needs AI key
      </Badge>
    );
  switch (status) {
    case "completed":
      return (
        <Badge tone="success">
          <CheckCircle2 /> Ready
        </Badge>
      );
    case "processing":
      return (
        <Badge tone="primary">
          <Loader2 className="animate-spin" /> Processing
        </Badge>
      );
    case "queued":
      return (
        <Badge tone="neutral">
          <Clock /> Queued
        </Badge>
      );
    case "failed":
      return (
        <Badge tone="danger">
          <AlertTriangle /> Failed
        </Badge>
      );
  }
}

export const CATEGORY_LABEL: Record<ContentCategory, string> = {
  auto: "Auto-detect",
  gaming: "Gaming",
  podcast: "Podcast",
  comedy: "Comedy",
  education: "Education",
  reaction: "Reaction",
  storytelling: "Storytelling",
};

export function DemoBanner({ className }: { className?: string }) {
  if (API_MODE !== "demo") return null;
  return (
    <div className={cn("flex items-center gap-2 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning", className)}>
      <FlaskConical className="size-3.5 shrink-0" />
      <span>
        <b>Demo data.</b> The backend isn&apos;t connected yet (Phase 1), so projects, progress and clips are local samples. Set{" "}
        <code className="font-mono">NEXT_PUBLIC_API_MODE=live</code> once the API is running.
      </span>
    </div>
  );
}

/** Live mode: tells you when the local API isn't running. */
export function BackendOfflineBanner({ className }: { className?: string }) {
  const { error } = useSystem();
  if (API_MODE !== "live" || !error) return null;
  return (
    <div className={cn("flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger", className)}>
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
      <span>
        <b>Backend not reachable.</b> Start it from <code className="font-mono">apps/api</code> with{" "}
        <code className="font-mono">.venv\Scripts\python -m uvicorn app.main:app --port 8000</code>
      </span>
    </div>
  );
}

/** Whole-video energy curve with clip markers, which shows that analysis covered the full source. */
export function EnergyChart({
  curve,
  durationSec,
  markers,
  activeId,
  onSelect,
  className,
}: {
  curve: number[];
  durationSec: number;
  markers: { id: string; start: number; end: number; score: number }[];
  activeId?: string;
  onSelect?: (id: string) => void;
  className?: string;
}) {
  const w = 1000;
  const h = 120;
  const pts = curve.map((v, i) => [(i / (curve.length - 1)) * w, h - v * (h - 10)] as const);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <div className={cn("relative", className)}>
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="h-28 w-full" role="img" aria-label="Audience energy across the full video">
        <defs>
          <linearGradient id="energy-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--primary)" stopOpacity="0.35" />
            <stop offset="100%" stopColor="var(--primary)" stopOpacity="0" />
          </linearGradient>
        </defs>
        {markers.map((m) => (
          <rect
            key={m.id}
            x={(m.start / durationSec) * w}
            width={Math.max(6, ((m.end - m.start) / durationSec) * w)}
            y={0}
            height={h}
            fill={m.id === activeId ? "var(--accent)" : "var(--primary)"}
            opacity={m.id === activeId ? 0.35 : 0.14}
          />
        ))}
        <path d={`${line} L${w},${h} L0,${h} Z`} fill="url(#energy-fill)" />
        <path d={line} fill="none" stroke="var(--primary)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      {onSelect && (
        <div className="absolute inset-0">
          {markers.map((m) => (
            <button
              key={m.id}
              onClick={() => onSelect(m.id)}
              className="absolute top-0 h-full min-w-3 cursor-pointer"
              style={{ left: `${(m.start / durationSec) * 100}%`, width: `${Math.max(0.6, ((m.end - m.start) / durationSec) * 100)}%` }}
              aria-label={`Jump to clip at score ${m.score}`}
            >
              <span className="absolute -top-1 left-1/2 -translate-x-1/2 rounded bg-surface-3 px-1 font-mono text-[9px] text-foreground ring-1 ring-border">{m.score}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function EmptyState({ icon, title, description, action }: { icon: React.ReactNode; title: string; description: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-border px-6 py-14 text-center">
      <div className="mb-3 grid size-11 place-items-center rounded-xl bg-surface-2 text-muted [&_svg]:size-5">{icon}</div>
      <h3 className="text-sm font-semibold">{title}</h3>
      <p className="mt-1 max-w-sm text-sm text-muted">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
        {description && <div className="mt-1 text-sm text-muted">{description}</div>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
