"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ClipPatch, type ClipSort, type CreateProjectInput, type Project } from ".";

export const keys = {
  projects: ["projects"] as const,
  project: (id: string) => ["project", id] as const,
  clips: (projectId: string, sort: ClipSort) => ["clips", projectId, sort] as const,
  clip: (id: string) => ["clip", id] as const,
};

const isActive = (p?: Project) => p?.status === "queued" || p?.status === "processing";

export function useProjects() {
  return useQuery({
    queryKey: keys.projects,
    queryFn: () => api.listProjects(),
    refetchInterval: (q) => (q.state.data?.some(isActive) ? 3000 : false),
  });
}

export function useProject(id: string) {
  return useQuery({
    queryKey: keys.project(id),
    queryFn: () => api.getProject(id),
    refetchInterval: (q) => (isActive(q.state.data) ? 1000 : false),
  });
}

export function useClips(projectId: string, sort: ClipSort = "score", enabled = true) {
  return useQuery({ queryKey: keys.clips(projectId, sort), queryFn: () => api.listClips(projectId, sort), enabled });
}

export function useClip(id: string) {
  return useQuery({ queryKey: keys.clip(id), queryFn: () => api.getClip(id) });
}

/** Backend status; doubles as a liveness check (errors when the API is down). */
export function useSystem() {
  return useQuery({ queryKey: ["system"], queryFn: () => api.system(), refetchInterval: (q) => (q.state.error ? 5000 : 30_000), retry: false });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateProjectInput) => api.createProject(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.projects }),
  });
}

export function useRetryProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.retryProject(id),
    onSuccess: (p) => {
      qc.setQueryData(keys.project(p.id), p);
      qc.invalidateQueries({ queryKey: keys.projects });
    },
  });
}

export function useDeleteProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteProject(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.projects }),
  });
}

export function useUpdateClip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: ClipPatch }) => api.updateClip(id, patch),
    onSuccess: (clip) => {
      qc.setQueryData(keys.clip(clip.id), clip);
      qc.invalidateQueries({ queryKey: ["clips", clip.projectId] });
    },
  });
}

export function useClipAction(action: "render" | "regenerate") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => (action === "render" ? api.renderClip(id) : api.regenerateClip(id)),
    onSuccess: (clip) => {
      qc.setQueryData(keys.clip(clip.id), clip);
      qc.invalidateQueries({ queryKey: ["clips", clip.projectId] });
    },
  });
}
