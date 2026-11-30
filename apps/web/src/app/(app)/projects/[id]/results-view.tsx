"use client";

import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, ArchiveRestore, Brain, ChevronDown, Clock, Copy, Download, Film, Pencil, RefreshCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, type Clip, type ClipSort, type ScoreBreakdown } from "@/lib/api";
import { useClips, useProject } from "@/lib/api/hooks";
import { cn, formatDuration, formatTimestamp } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/controls";
import { Badge, Card, CardContent, CardHeader, CardTitle, Skeleton } from "@/components/ui/primitives";
import { CATEGORY_LABEL, EmptyState, EnergyChart, ScoreRing, StatusBadge, VideoThumb } from "@/components/app/bits";
import { ClipPlayer } from "@/components/app/clip-player";
import { copyText, exportLabel, isExporting, useDownloadAll, useDownloadClip, useRegenerateClip, zipLabel } from "@/components/app/clip-actions";

const SORTS: { value: ClipSort; label: string }[] = [
  { value: "score", label: "Highest engagement" },
  { value: "entertaining", label: "Most entertaining" },
  { value: "educational", label: "Most educational" },
  { value: "shortest", label: "Shortest first" },
  { value: "longest", label: "Longest first" },
];

const BREAKDOWN: { key: keyof ScoreBreakdown; label: string }[] = [
  { key: "hook", label: "Hook" },
  { key: "emotion", label: "Emotion" },
  { key: "standalone", label: "Standalone" },
  { key: "payoff", label: "Payoff" },
  { key: "novelty", label: "Novelty" },
  { key: "shareability", label: "Shareability" },
];

function ScoreBars({ scores }: { scores: ScoreBreakdown }) {
  return (
    <div className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
      {BREAKDOWN.map(({ key, label }) => (
        <div key={key}>
          <div className="flex justify-between text-[11px] text-subtle">
            <span>{label}</span>
            <span className="font-mono tabular-nums">{scores[key]}</span>
          </div>
          <div className="mt-1 h-1 rounded-full bg-surface-3">
            <div className="h-full rounded-full bg-primary/80" style={{ width: `${scores[key]}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function ClipRow({ clip, selected, onSelect, projectId }: { clip: Clip; selected: boolean; onSelect: () => void; projectId: string }) {
  const [open, setOpen] = useState(false);
  const dl = useDownloadClip();
  const regen = useRegenerateClip();
  const duration = clip.edit.trimEnd - clip.edit.trimStart;

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn("rounded-2xl border bg-surface transition-colors", selected ? "border-primary/60 ring-1 ring-primary/30" : "border-border hover:border-border-strong")}
    >
      <div role="button" tabIndex={0} onClick={onSelect} onKeyDown={(e) => e.key === "Enter" && onSelect()} className="flex cursor-pointer gap-4 p-4">
        <div className="flex flex-col items-center gap-1">
          <ScoreRing score={clip.score} size={52} />
          <span className="font-mono text-[10px] text-subtle">#{clip.rank}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {clip.tags.map((t) => (
              <Badge key={t} tone={t === "educational" || t === "insight" ? "accent" : t === "controversial" ? "warning" : "primary"}>
                {t}
              </Badge>
            ))}
          </div>
          <h3 className="mt-1.5 font-medium leading-snug">{clip.title}</h3>
          <p className="mt-1 flex items-center gap-1.5 font-mono text-xs text-muted">
            <Clock className="size-3" />
            {formatTimestamp(clip.edit.trimStart)} → {formatTimestamp(clip.edit.trimEnd)} · {formatDuration(duration)}
          </p>
          <p className="mt-2 line-clamp-2 text-sm text-muted">{clip.description}</p>
        </div>
      </div>

      <div className="px-4 pb-4">
        <button onClick={() => setOpen((o) => !o)} className="flex items-center gap-1 text-xs text-muted hover:text-foreground" aria-expanded={open}>
          <Brain className="size-3.5" /> Why the AI picked this
          <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
        </button>
        <AnimatePresence initial={false}>
          {open && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
              <div className="mt-3 space-y-4 rounded-xl bg-surface-2 p-4">
                <p className="text-sm">{clip.reason}</p>
                <ScoreBars scores={clip.scores} />
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <span className="text-[11px] uppercase tracking-wide text-subtle">Suggested caption</span>
                    <button onClick={() => copyText(`${clip.caption}\n\n${clip.hashtags.join(" ")}`, "Caption copied")} className="flex items-center gap-1 text-xs text-muted hover:text-foreground">
                      <Copy className="size-3" /> Copy
                    </button>
                  </div>
                  <p className="text-sm">{clip.caption}</p>
                  <p className="mt-1 text-sm text-primary">{clip.hashtags.join(" ")}</p>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="mt-3 flex flex-wrap gap-2">
          <Button asChild size="sm">
            <Link href={`/projects/${projectId}/studio/${clip.id}`}>
              <Pencil /> Edit
            </Link>
          </Button>
          <Button size="sm" variant="secondary" loading={dl.pending || isExporting(clip)} onClick={() => dl.download(clip)}>
            {!isExporting(clip) && <Download />} {exportLabel(clip)}
          </Button>
          <Button size="sm" variant="ghost" loading={regen.pending} onClick={() => regen.regenerate(clip)}>
            <RefreshCw /> Regenerate
          </Button>
        </div>
        {clip.renderStatus === "failed" && clip.renderError && <p className="mt-2 text-xs text-danger">Export failed: {clip.renderError}</p>}
      </div>
    </motion.div>
  );
}

export function ResultsView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [sort, setSort] = useState<ClipSort>("score");
  const { data: p, error, isLoading } = useProject(id);
  const { data: clips, isLoading: clipsLoading } = useClips(id, sort, p?.status === "completed");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const all = useDownloadAll();

  useEffect(() => {
    if (p && p.status !== "completed") router.replace(`/projects/${id}/processing`);
  }, [p, id, router]);

  const selected = clips?.find((c) => c.id === selectedId) ?? clips?.[0];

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
  if (p.status !== "completed") return <Skeleton className="h-96" />;

  const byScore = [...(clips ?? [])].sort((a, b) => b.score - a.score);

  return (
    <div className="space-y-6">
      {/* header */}
      <div className="flex flex-col gap-5 sm:flex-row">
        <VideoThumb src={p.thumbnailUrl} title={p.title} durationSec={p.durationSec} className="aspect-video w-full shrink-0 sm:w-64" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={p.status} />
            {p.detectedCategory && <Badge tone="accent">{CATEGORY_LABEL[p.detectedCategory]}</Badge>}
          </div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{p.title}</h1>
          {p.channel && <p className="text-sm text-muted">{p.channel}</p>}
          <div className="mt-4 grid max-w-lg grid-cols-3 gap-3">
            {[
              { label: "Duration", value: formatDuration(p.durationSec) },
              { label: "Clips", value: p.clipCount },
              { label: "Top score", value: p.topScore ?? "–" },
            ].map((s) => (
              <div key={s.label} className="rounded-xl border border-border bg-surface px-3 py-2">
                <p className="text-[11px] text-subtle">{s.label}</p>
                <p className="font-semibold tabular-nums">{s.value}</p>
              </div>
            ))}
          </div>
        </div>
        <div className="flex gap-2 sm:flex-col">
          <Button
            variant="secondary"
            disabled={!clips?.length}
            loading={all.pending || !!clips?.some(isExporting)}
            onClick={() => all.run(p.id, clips ?? [])}
          >
            {!clips?.some(isExporting) && <ArchiveRestore />} {zipLabel(clips ?? [])}
          </Button>
        </div>
      </div>

      {/* analysis */}
      {p.summary && (
        <Card>
          <CardHeader className="flex-row items-center gap-2">
            <Sparkles className="size-4 text-primary" />
            <CardTitle>AI analysis</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <p className="max-w-3xl text-sm text-muted">{p.summary.overview}</p>
            <div className="flex flex-wrap gap-1.5">
              {p.summary.keyThemes.map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
            <div>
              <div className="mb-2 flex items-center justify-between text-[11px] text-subtle">
                <span>Energy across the full video. Highlighted areas are the selected clips.</span>
              </div>
              <EnergyChart
                curve={p.summary.energyCurve}
                durationSec={p.durationSec}
                markers={byScore.map((c) => ({ id: c.id, start: c.start, end: c.end, score: c.score }))}
                activeId={selected?.id}
                onSelect={setSelectedId}
              />
              <div className="mt-1 flex justify-between font-mono text-[10px] text-subtle">
                <span>0:00</span>
                <span>{formatTimestamp(p.durationSec / 2)}</span>
                <span>{formatTimestamp(p.durationSec)}</span>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* clips */}
      <div className="grid gap-6 lg:grid-cols-[1fr_340px] xl:grid-cols-[1fr_380px]">
        <section>
          <div className="mb-3 flex items-center justify-between gap-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Film className="size-4" /> {clips?.length ?? 0} clips
            </h2>
            <Select aria-label="Sort clips" value={sort} onValueChange={(v) => setSort(v as ClipSort)} options={SORTS} className="w-48" />
          </div>
          <div className="space-y-3">
            {clipsLoading && [0, 1, 2].map((i) => <Skeleton key={i} className="h-36" />)}
            {clips?.map((c) => (
              <ClipRow key={c.id} clip={c} projectId={p.id} selected={c.id === selected?.id} onSelect={() => setSelectedId(c.id)} />
            ))}
            {clips?.length === 0 && (
              <EmptyState icon={<Film />} title="No strong moments found" description="The AI didn't find any moments above the quality bar. Try a different content type, or a longer clip length." />
            )}
          </div>
        </section>

        <aside className="order-first lg:order-none">
          {selected && (
            <div className="lg:sticky lg:top-20">
              <Card className="p-4">
                <ClipPlayer key={selected.id} clip={selected} edit={selected.edit} src={api.clipPreviewUrl(selected)} maxHeight="62vh" />
                <p className="mt-3 line-clamp-2 text-sm font-medium">{selected.title}</p>
                <Button asChild size="sm" className="mt-3 w-full">
                  <Link href={`/projects/${p.id}/studio/${selected.id}`}>
                    <Pencil /> Open in studio
                  </Link>
                </Button>
              </Card>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
