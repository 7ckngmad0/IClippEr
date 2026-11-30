"use client";

import { motion } from "framer-motion";
import { MoreHorizontal, RotateCcw, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { toast } from "sonner";
import { SETUP_ERROR_CODES, type Project } from "@/lib/api";
import { useDeleteProject, useRetryProject } from "@/lib/api/hooks";
import { formatRelative } from "@/lib/utils";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/controls";
import { Progress } from "@/components/ui/primitives";
import { CATEGORY_LABEL, ScoreRing, StatusBadge, VideoThumb, YouTubeIcon } from "./bits";

export function projectHref(p: Project) {
  return p.status === "completed" ? `/projects/${p.id}` : `/projects/${p.id}/processing`;
}

export function ProjectCard({ project: p, index = 0 }: { project: Project; index?: number }) {
  const retry = useRetryProject();
  const remove = useDeleteProject();
  const active = p.status === "queued" || p.status === "processing";

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: Math.min(index, 8) * 0.04 }}
      className="group relative flex flex-col overflow-hidden rounded-2xl border border-border bg-surface transition-colors hover:border-border-strong"
    >
      <Link href={projectHref(p)} className="absolute inset-0 z-0" aria-label={`Open ${p.title}`} />
      <VideoThumb src={p.thumbnailUrl} title={p.title} durationSec={p.durationSec} className="aspect-video rounded-none">
        {p.topScore != null && (
          <div className="absolute left-2 top-2 rounded-full bg-black/60 p-0.5 backdrop-blur">
            <ScoreRing score={p.topScore} size={34} />
          </div>
        )}
      </VideoThumb>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="flex items-start gap-2">
          <h3 className="line-clamp-2 flex-1 text-sm font-medium leading-snug">{p.title}</h3>
          <DropdownMenu>
            <DropdownMenuTrigger className="relative z-10 -mr-1 rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-foreground" aria-label="Project actions">
              <MoreHorizontal className="size-4" />
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              {p.status === "failed" && (
                <DropdownMenuItem onSelect={() => retry.mutate(p.id, { onSuccess: () => toast.success("Retrying from the failed stage") })}>
                  <RotateCcw /> Retry
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                destructive
                onSelect={() => {
                  if (confirm(`Delete "${p.title}" and all its clips?`)) remove.mutate(p.id, { onSuccess: () => toast.success("Project deleted") });
                }}
              >
                <Trash2 /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        {active ? (
          <div className="space-y-1.5">
            <Progress value={p.progress} />
            <p className="text-xs text-muted">{Math.round(p.progress * 100)}% · {p.stages.find((s) => s.status === "running")?.detail ?? "Waiting for a worker"}</p>
          </div>
        ) : p.status === "failed" ? (
          <p className={`line-clamp-2 text-xs ${SETUP_ERROR_CODES.includes(p.error?.code ?? "") ? "text-muted" : "text-danger"}`}>{p.error?.message}</p>
        ) : null}
        <div className="mt-auto flex flex-wrap items-center gap-2 text-xs text-subtle">
          <StatusBadge status={p.status} errorCode={p.error?.code} />
          {p.status === "completed" && <span>{p.clipCount} clips</span>}
          {p.detectedCategory && <span>· {CATEGORY_LABEL[p.detectedCategory]}</span>}
          <span className="ml-auto flex items-center gap-1">
            {p.sourceType === "youtube" ? <YouTubeIcon className="size-3.5" /> : <Upload className="size-3.5" />}
            {formatRelative(p.createdAt)}
          </span>
        </div>
      </div>
    </motion.div>
  );
}
