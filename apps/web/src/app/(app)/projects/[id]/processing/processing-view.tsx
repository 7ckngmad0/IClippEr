"use client";

import { motion } from "framer-motion";
import { AlertTriangle, AudioLines, Brain, Check, Crop, Download, FileAudio, Loader2, RotateCcw, ScanSearch, Sparkles } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect } from "react";
import { ApiError, SETUP_ERROR_CODES, type PipelineStage, type StageProgress } from "@/lib/api";
import { useProject, useRetryProject } from "@/lib/api/hooks";
import { cn, formatDuration } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, Progress, Skeleton } from "@/components/ui/primitives";
import { EmptyState, StatusBadge, VideoThumb } from "@/components/app/bits";

const STAGE_META: Record<PipelineStage, { label: string; icon: React.ElementType; hint: string }> = {
  ingest: { label: "Import source", icon: Download, hint: "Validating access and fetching the media" },
  prepare: { label: "Prepare media", icon: FileAudio, hint: "Extracting audio and a thumbnail" },
  transcribe: { label: "Transcribe", icon: AudioLines, hint: "Word-level speech-to-text across the full video" },
  analyze: { label: "Analyze signals", icon: ScanSearch, hint: "Audio energy, laughter, scene cuts and faces" },
  detect: { label: "Detect moments", icon: Brain, hint: "AI mines candidates in every segment, then ranks them" },
  reframe: { label: "Reframe", icon: Crop, hint: "Tracking speakers for vertical crops" },
  render: { label: "Render", icon: Sparkles, hint: "Encoding final clips" },
};

function StageRow({ s, index }: { s: StageProgress; index: number }) {
  const meta = STAGE_META[s.stage];
  const Icon = meta.icon;
  return (
    <motion.li initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: index * 0.05 }} className="flex items-center gap-4 py-3">
      <div
        className={cn(
          "grid size-9 shrink-0 place-items-center rounded-xl border transition-colors",
          s.status === "done" && "border-success/30 bg-success/10 text-success",
          s.status === "running" && "border-primary/40 bg-primary/10 text-primary",
          s.status === "failed" && "border-danger/30 bg-danger/10 text-danger",
          (s.status === "pending" || s.status === "skipped") && "border-border bg-surface-2 text-subtle",
        )}
      >
        {s.status === "done" ? <Check className="size-4" /> : s.status === "running" ? <Loader2 className="size-4 animate-spin" /> : s.status === "failed" ? <AlertTriangle className="size-4" /> : <Icon className="size-4" />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-2">
          <p className={cn("text-sm font-medium", s.status === "pending" && "text-muted")}>{meta.label}</p>
          {s.status === "running" && <span className="font-mono text-xs text-muted tabular-nums">{Math.round(s.progress * 100)}%</span>}
        </div>
        <p className="truncate text-xs text-subtle">{s.detail ?? meta.hint}</p>
        {s.status === "running" && <Progress value={s.progress} className="mt-2 h-1" />}
      </div>
    </motion.li>
  );
}

export function ProcessingView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: p, error, isLoading } = useProject(id);
  const retry = useRetryProject();

  useEffect(() => {
    if (p?.status === "completed") {
      const t = setTimeout(() => router.replace(`/projects/${id}`), 1200);
      return () => clearTimeout(t);
    }
  }, [p?.status, id, router]);

  if (isLoading) return <Skeleton className="h-96" />;
  if (error || !p)
    return (
      <EmptyState
        icon={<AlertTriangle />}
        title="Project not found"
        description={error instanceof ApiError ? error.message : "It may have been deleted, or you don't have access to it."}
        action={
          <Button asChild variant="secondary">
            <Link href="/projects">Back to projects</Link>
          </Button>
        }
      />
    );

  const pct = Math.round(p.progress * 100);

  return (
    <div className="mx-auto max-w-3xl">
      <Card className="overflow-hidden">
        <div className="relative">
          <VideoThumb src={p.thumbnailUrl} title={p.title} className="aspect-[21/9] rounded-none" />
          <div className="absolute inset-0 bg-gradient-to-t from-surface via-surface/70 to-transparent" />
          <div className="absolute inset-x-0 bottom-0 flex items-end gap-4 p-5">
            <div className="min-w-0 flex-1">
              <StatusBadge status={p.status} errorCode={p.error?.code} />
              <h1 className="mt-2 line-clamp-2 text-lg font-semibold tracking-tight sm:text-xl">{p.title}</h1>
              <p className="mt-0.5 text-xs text-muted">
                {formatDuration(p.durationSec)} · up to {p.settings.clipCount} clips · {p.settings.clipDuration}s · {p.settings.aspectRatio}
              </p>
            </div>
            <div className="text-right">
              <div className="font-mono text-3xl font-semibold tabular-nums">{pct}%</div>
            </div>
          </div>
        </div>
        <div className="p-5 pt-2">
          <Progress value={p.progress} className="h-2" />

          {p.status === "failed" && p.error && SETUP_ERROR_CODES.includes(p.error.code) && (
            <div className="mt-5 flex flex-col gap-3 rounded-xl border border-primary/30 bg-primary/10 p-4 sm:flex-row sm:items-center">
              <Sparkles className="size-5 shrink-0 text-primary" />
              <div className="flex-1">
                <p className="text-sm font-medium">{p.error.code === "llm_not_configured" ? "Almost there: add an AI key" : "Imported, waiting for the next phase"}</p>
                <p className="text-xs text-muted">{p.error.message}</p>
              </div>
              <Button variant="secondary" size="sm" loading={retry.isPending} onClick={() => retry.mutate(p.id)}>
                <RotateCcw /> Continue
              </Button>
            </div>
          )}

          {p.status === "failed" && p.error && !SETUP_ERROR_CODES.includes(p.error.code) && (
            <div className="mt-5 flex flex-col gap-3 rounded-xl border border-danger/30 bg-danger/10 p-4 sm:flex-row sm:items-center">
              <AlertTriangle className="size-5 shrink-0 text-danger" />
              <div className="flex-1">
                <p className="text-sm font-medium text-danger">Processing failed</p>
                <p className="text-xs text-muted">
                  {p.error.message} <span className="font-mono">({p.error.code})</span>
                </p>
              </div>
              {p.error.retryable && (
                <Button variant="secondary" size="sm" loading={retry.isPending} onClick={() => retry.mutate(p.id)}>
                  <RotateCcw /> Retry
                </Button>
              )}
            </div>
          )}

          {p.status === "completed" && (
            <motion.div initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} className="mt-5 flex items-center gap-3 rounded-xl border border-success/30 bg-success/10 p-4">
              <Sparkles className="size-5 text-success" />
              <p className="flex-1 text-sm">Found {p.clipCount} clips. Opening results…</p>
            </motion.div>
          )}

          <ul className="mt-4 divide-y divide-border">
            {p.stages.map((s, i) => (
              <StageRow key={s.stage} s={s} index={i} />
            ))}
          </ul>

          {(p.status === "processing" || p.status === "queued") && (
            <p className="mt-4 text-center text-xs text-subtle">Processing runs in the background. You can leave this page and come back anytime.</p>
          )}
        </div>
      </Card>
    </div>
  );
}
