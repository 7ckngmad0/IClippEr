"use client";

import { useQueries } from "@tanstack/react-query";
import { ArrowRight, Clapperboard, Clock, FolderKanban, Gauge, Plus, Sparkles } from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import { keys, useProjects } from "@/lib/api/hooks";
import { formatTimestamp } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Skeleton } from "@/components/ui/primitives";
import { EmptyState, PageHeader, ScoreRing } from "@/components/app/bits";
import { ProjectCard } from "@/components/app/project-card";
import { UrlInput } from "@/components/app/url-input";

function Stat({ icon: Icon, label, value, hint }: { icon: React.ElementType; label: string; value: React.ReactNode; hint?: string }) {
  return (
    <Card className="p-4">
      <div className="flex items-center gap-2 text-xs text-muted">
        <Icon className="size-3.5" /> {label}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-subtle">{hint}</div>}
    </Card>
  );
}

export default function DashboardPage() {
  const { data: projects, isLoading } = useProjects();

  const completed = (projects ?? []).filter((p) => p.status === "completed");
  const clipQueries = useQueries({
    queries: completed.slice(0, 6).map((p) => ({ queryKey: keys.clips(p.id, "score"), queryFn: () => api.listClips(p.id, "score") })),
  });
  const topClips = clipQueries
    .flatMap((q) => q.data ?? [])
    .sort((a, b) => b.score - a.score)
    .slice(0, 5);
  const totalClips = completed.reduce((a, p) => a + p.clipCount, 0);
  const minutesProcessed = Math.round(completed.reduce((a, p) => a + p.durationSec, 0) / 60);
  const avgTop = completed.length ? Math.round(completed.reduce((a, p) => a + (p.topScore ?? 0), 0) / completed.length) : null;
  const titleOf = (projectId: string) => projects?.find((p) => p.id === projectId)?.title ?? "";

  return (
    <div>
      <PageHeader
        title="Dashboard"
        description="Paste a link to find the best moments in your next video."
        actions={
          <Button asChild>
            <Link href="/import">
              <Plus /> New video
            </Link>
          </Button>
        }
      />

      <Card className="relative mb-8 overflow-hidden p-6 sm:p-8">
        <div className="pointer-events-none absolute -right-24 -top-24 size-72 rounded-full bg-primary/20 blur-3xl" />
        <div className="relative">
          <div className="mb-4 flex items-center gap-2 text-sm font-medium">
            <Sparkles className="size-4 text-primary" /> Clip a new video
          </div>
          <UrlInput />
        </div>
      </Card>

      <div className="mb-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat icon={FolderKanban} label="Projects" value={projects?.length ?? "–"} />
        <Stat icon={Clapperboard} label="Clips generated" value={totalClips} />
        <Stat icon={Clock} label="Minutes analyzed" value={minutesProcessed} hint="Across finished videos" />
        <Stat icon={Gauge} label="Avg. top score" value={avgTop ?? "–"} hint="Best clip per video" />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <section>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">Recent projects</h2>
            <Link href="/projects" className="flex items-center gap-1 text-xs text-muted hover:text-foreground">
              View all <ArrowRight className="size-3.5" />
            </Link>
          </div>
          {isLoading ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {[0, 1].map((i) => (
                <Skeleton key={i} className="h-64" />
              ))}
            </div>
          ) : projects?.length ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {projects.slice(0, 4).map((p, i) => (
                <ProjectCard key={p.id} project={p} index={i} />
              ))}
            </div>
          ) : (
            <EmptyState
              icon={<Clapperboard />}
              title="No projects yet"
              description="Paste a YouTube link or upload a video. The AI will analyze the full video and rank its best moments."
              action={
                <Button asChild>
                  <Link href="/import">Import a video</Link>
                </Button>
              }
            />
          )}
        </section>

        <Card>
          <CardHeader>
            <CardTitle>Top predicted clips</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1">
            {topClips.length === 0 && <p className="py-6 text-center text-sm text-muted">Your highest-scoring clips will show up here.</p>}
            {topClips.map((c) => (
              <Link
                key={c.id}
                href={`/projects/${c.projectId}/studio/${c.id}`}
                className="-mx-2 flex items-center gap-3 rounded-xl p-2 transition-colors hover:bg-surface-2"
              >
                <ScoreRing score={c.score} size={38} />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{c.title}</p>
                  <p className="truncate text-xs text-subtle">
                    {formatTimestamp(c.start)} · {titleOf(c.projectId)}
                  </p>
                </div>
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
