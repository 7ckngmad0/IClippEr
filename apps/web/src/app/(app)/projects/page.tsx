"use client";

import { FolderKanban, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { ProjectStatus } from "@/lib/api";
import { useProjects } from "@/lib/api/hooks";
import { Button } from "@/components/ui/button";
import { Select, Tabs, TabsList, TabsTrigger } from "@/components/ui/controls";
import { Input, Skeleton } from "@/components/ui/primitives";
import { EmptyState, PageHeader } from "@/components/app/bits";
import { ProjectCard } from "@/components/app/project-card";

type Filter = "all" | "active" | ProjectStatus;

export default function ProjectsPage() {
  const { data: projects, isLoading } = useProjects();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState("newest");

  const list = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (projects ?? [])
      .filter((p) => !term || p.title.toLowerCase().includes(term) || p.channel?.toLowerCase().includes(term))
      .filter((p) => filter === "all" || (filter === "active" ? p.status === "queued" || p.status === "processing" : p.status === filter))
      .sort((a, b) =>
        sort === "newest"
          ? b.createdAt.localeCompare(a.createdAt)
          : sort === "oldest"
            ? a.createdAt.localeCompare(b.createdAt)
            : sort === "score"
              ? (b.topScore ?? -1) - (a.topScore ?? -1)
              : b.durationSec - a.durationSec,
      );
  }, [projects, q, filter, sort]);

  return (
    <div>
      <PageHeader
        title="Projects"
        description="Every video you've imported, with its processing history."
        actions={
          <Button asChild>
            <Link href="/import">
              <Plus /> New video
            </Link>
          </Button>
        }
      />
      <div className="mb-5 flex flex-col gap-3 md:flex-row md:items-center">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search projects…" className="pl-9" aria-label="Search projects" />
        </div>
        <Tabs value={filter} onValueChange={(v) => setFilter(v as Filter)}>
          <TabsList>
            <TabsTrigger value="all">All</TabsTrigger>
            <TabsTrigger value="completed">Ready</TabsTrigger>
            <TabsTrigger value="active">Processing</TabsTrigger>
            <TabsTrigger value="failed">Failed</TabsTrigger>
          </TabsList>
        </Tabs>
        <Select
          aria-label="Sort projects"
          value={sort}
          onValueChange={setSort}
          className="md:w-44"
          options={[
            { value: "newest", label: "Newest first" },
            { value: "oldest", label: "Oldest first" },
            { value: "score", label: "Top score" },
            { value: "length", label: "Longest video" },
          ]}
        />
      </div>

      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-64" />
          ))}
        </div>
      ) : list.length ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {list.map((p, i) => (
            <ProjectCard key={p.id} project={p} index={i} />
          ))}
        </div>
      ) : (
        <EmptyState
          icon={<FolderKanban />}
          title={projects?.length ? "No matching projects" : "No projects yet"}
          description={projects?.length ? "Try a different search or filter." : "Import a video to get started."}
          action={
            !projects?.length && (
              <Button asChild>
                <Link href="/import">Import a video</Link>
              </Button>
            )
          }
        />
      )}
    </div>
  );
}
