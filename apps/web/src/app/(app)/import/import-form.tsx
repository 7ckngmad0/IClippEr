"use client";

import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, CheckCircle2, FileVideo, Link2, RectangleHorizontal, RectangleVertical, Sparkles, Square, Upload, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api, ApiError, type AspectRatio, type ContentCategory, type ProjectSettings, type YouTubeValidation } from "@/lib/api";
import { useCreateProject } from "@/lib/api/hooks";
import { CAPTION_STYLES } from "@/lib/caption-styles";
import { parseYouTubeId } from "@/lib/youtube";
import { cn, formatDuration } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Select, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/controls";
import { Badge, Card, Input, Label, Progress } from "@/components/ui/primitives";
import { CATEGORY_LABEL, PageHeader, VideoThumb } from "@/components/app/bits";

const MAX_UPLOAD_BYTES = 8 * 1024 ** 3; // 8 GB; enforced again by the API
const CLIP_COUNTS = [3, 5, 10, 15];
const MAX_CLIPS = 50;
const DURATIONS: ProjectSettings["clipDuration"][] = [15, 30, 45, 60, 90];
const FORMATS: { value: AspectRatio; label: string; hint: string; icon: React.ElementType }[] = [
  { value: "9:16", label: "Vertical", hint: "TikTok, Shorts, Reels", icon: RectangleVertical },
  { value: "1:1", label: "Square", hint: "Feed posts", icon: Square },
  { value: "16:9", label: "Landscape", hint: "YouTube, X", icon: RectangleHorizontal },
];

function Choice({ active, disabled, onClick, children, className }: { active: boolean; disabled?: boolean; onClick: () => void; children: React.ReactNode; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={active}
      className={cn(
        "relative rounded-lg border px-3 py-2 text-sm transition-all disabled:cursor-not-allowed disabled:opacity-40",
        active ? "border-primary bg-primary/10 text-foreground" : "border-border bg-surface-2 text-muted hover:border-border-strong hover:text-foreground",
        className,
      )}
    >
      {children}
    </button>
  );
}

function readDuration(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const v = document.createElement("video");
    v.preload = "metadata";
    v.onloadedmetadata = () => {
      resolve(Number.isFinite(v.duration) ? v.duration : null);
      URL.revokeObjectURL(url);
    };
    v.onerror = () => {
      resolve(null);
      URL.revokeObjectURL(url);
    };
    v.src = url;
  });
}

export function ImportForm() {
  const router = useRouter();
  const params = useSearchParams();
  const create = useCreateProject();

  // A URL handed over from the landing page or dashboard is checked on arrival.
  const initialUrl = params.get("url");
  const initialValid = !!initialUrl && !!parseYouTubeId(initialUrl);
  const [tab, setTab] = useState(params.get("tab") === "upload" ? "upload" : "youtube");
  const [url, setUrl] = useState(initialUrl ?? "");
  const [validating, setValidating] = useState(initialValid);
  const [validation, setValidation] = useState<YouTubeValidation | null>(null);
  const [urlError, setUrlError] = useState<string | null>(initialUrl && !initialValid ? "Enter a valid YouTube video URL (watch, youtu.be, shorts or live link)." : null);

  const [file, setFile] = useState<File | null>(null);
  const [fileDuration, setFileDuration] = useState<number | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const [customCount, setCustomCount] = useState(false);
  const [settings, setSettings] = useState<ProjectSettings>({
    clipCount: 5,
    clipDuration: 45,
    aspectRatio: "9:16",
    category: "auto",
    captionStyleId: "bold-pop",
    language: "auto",
  });
  const set = <K extends keyof ProjectSettings>(k: K, v: ProjectSettings[K]) => setSettings((s) => ({ ...s, [k]: v }));

  const runValidation = useCallback((value: string) => {
    return api
      .validateYouTube(value)
      .then(setValidation)
      .catch((e) => setUrlError(e instanceof ApiError ? e.message : "Couldn't check that video. Try again."))
      .finally(() => setValidating(false));
  }, []);

  function validate() {
    setValidation(null);
    if (!parseYouTubeId(url)) {
      setUrlError("Enter a valid YouTube video URL (watch, youtu.be, shorts or live link).");
      return;
    }
    setUrlError(null);
    setValidating(true);
    runValidation(url);
  }

  useEffect(() => {
    if (initialValid) runValidation(initialUrl!);
  }, [initialValid, initialUrl, runValidation]);

  async function pickFile(f: File | undefined) {
    if (!f) return;
    if (!f.type.startsWith("video/")) {
      toast.error("That file isn't a video. Supported: MP4, MOV, MKV, WebM.");
      return;
    }
    if (f.size > MAX_UPLOAD_BYTES) {
      toast.error("Files up to 8 GB are supported.");
      return;
    }
    setFile(f);
    setFileDuration(await readDuration(f));
  }

  const needsUpload = tab === "upload" || validation?.mediaAccess === "upload_required";
  const ready = (tab === "youtube" ? !!validation?.processable && (!needsUpload || !!file) : !!file);

  async function submit() {
    if (!ready) return;
    try {
      let uploadId: string | undefined;
      if (needsUpload && file) {
        setUploadProgress(0);
        const up = await api.uploadFile(file, setUploadProgress);
        uploadId = up.uploadId;
        if (up.duplicateOf) toast.info("You've imported this exact file before. Its prepared media will be reused.");
      }
      const project = await create.mutateAsync({
        source:
          tab === "youtube" && !uploadId
            ? { type: "youtube", url }
            : { type: "upload", uploadId: uploadId!, fileName: file!.name, youtubeUrl: tab === "youtube" ? url : undefined },
        settings,
      });
      router.push(`/projects/${project.id}/processing`);
    } catch (e) {
      setUploadProgress(null);
      toast.error(e instanceof ApiError ? e.message : "Couldn't start processing.");
    }
  }

  const dropzone = (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        pickFile(e.dataTransfer.files[0]);
      }}
      className={cn(
        "rounded-xl border-2 border-dashed p-6 text-center transition-colors",
        dragging ? "border-primary bg-primary/5" : "border-border hover:border-border-strong",
      )}
    >
      <input ref={fileInput} type="file" accept="video/*" className="hidden" onChange={(e) => pickFile(e.target.files?.[0])} />
      {file ? (
        <div className="flex items-center gap-3 text-left">
          <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
            <FileVideo className="size-5" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{file.name}</p>
            <p className="text-xs text-muted">
              {(file.size / 1024 ** 2).toFixed(1)} MB{fileDuration ? ` · ${formatDuration(fileDuration)}` : ""}
            </p>
            {uploadProgress != null && <Progress value={uploadProgress} className="mt-2" />}
          </div>
          <button type="button" onClick={() => setFile(null)} className="rounded-md p-1 text-subtle hover:bg-surface-2" aria-label="Remove file">
            <X className="size-4" />
          </button>
        </div>
      ) : (
        <button type="button" onClick={() => fileInput.current?.click()} className="flex w-full flex-col items-center gap-2 py-4">
          <span className="grid size-11 place-items-center rounded-xl bg-surface-2 text-muted">
            <Upload className="size-5" />
          </span>
          <span className="text-sm font-medium">Drop a video or click to browse</span>
          <span className="text-xs text-subtle">MP4, MOV, MKV or WebM · up to 8 GB</span>
        </button>
      )}
    </div>
  );

  return (
    <div>
      <PageHeader title="New video" description="Import a long video. The AI analyzes all of it before picking clips." />

      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="space-y-6">
          <Card className="p-5">
            <Tabs value={tab} onValueChange={setTab}>
              <TabsList>
                <TabsTrigger value="youtube">
                  <Link2 /> YouTube link
                </TabsTrigger>
                <TabsTrigger value="upload">
                  <Upload /> Upload file
                </TabsTrigger>
              </TabsList>

              <TabsContent value="youtube" className="mt-5 space-y-4">
                <form
                  className="flex flex-col gap-2 sm:flex-row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    validate();
                  }}
                >
                  <Input
                    value={url}
                    onChange={(e) => {
                      setUrl(e.target.value);
                      setValidation(null);
                      setUrlError(null);
                    }}
                    placeholder="https://www.youtube.com/watch?v=…"
                    aria-label="YouTube URL"
                    aria-invalid={!!urlError}
                  />
                  <Button type="submit" variant="secondary" loading={validating} className="sm:w-28">
                    Check video
                  </Button>
                </form>
                {urlError && (
                  <p className="flex items-start gap-2 text-sm text-danger">
                    <AlertCircle className="mt-0.5 size-4 shrink-0" /> {urlError}
                  </p>
                )}
                <AnimatePresence>
                  {validation && (
                    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-4">
                      <div className="flex gap-4 rounded-xl border border-border bg-surface-2 p-3">
                        <VideoThumb src={validation.thumbnailUrl} title={validation.title} durationSec={validation.durationSec} className="aspect-video w-36 shrink-0 sm:w-44" />
                        <div className="min-w-0 py-1">
                          <p className="line-clamp-2 text-sm font-medium">{validation.title}</p>
                          <p className="mt-0.5 truncate text-xs text-muted">{validation.channel}</p>
                          <div className="mt-2">
                            {validation.processable ? (
                              <Badge tone="success">
                                <CheckCircle2 /> Can be processed
                              </Badge>
                            ) : (
                              <Badge tone="danger">
                                <AlertCircle /> Can&apos;t be processed
                              </Badge>
                            )}
                          </div>
                        </div>
                      </div>
                      {validation.reasons.length > 0 && (
                        <ul className="space-y-1 text-xs text-muted">
                          {validation.reasons.map((r) => (
                            <li key={r}>• {r}</li>
                          ))}
                        </ul>
                      )}
                      {validation.processable && validation.mediaAccess === "upload_required" && (
                        <div className="space-y-2">
                          <p className="text-sm">
                            We can&apos;t fetch this video&apos;s media directly. Upload your copy of the source (for example your YouTube Studio download) and we&apos;ll link it to this video.
                          </p>
                          {dropzone}
                        </div>
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>
              </TabsContent>

              <TabsContent value="upload" className="mt-5">
                {dropzone}
              </TabsContent>
            </Tabs>
          </Card>

          <Card className="space-y-6 p-5">
            <div>
              <Label>Number of clips</Label>
              <div className="mt-2 flex flex-wrap gap-2">
                {CLIP_COUNTS.map((n) => (
                  <Choice
                    key={n}
                    active={!customCount && settings.clipCount === n}
                    onClick={() => {
                      setCustomCount(false);
                      set("clipCount", n);
                    }}
                    className="min-w-14"
                  >
                    {n}
                  </Choice>
                ))}
                <Choice active={customCount} onClick={() => setCustomCount(true)}>
                  Custom
                </Choice>
                {customCount && (
                  <Input
                    type="number"
                    min={1}
                    max={MAX_CLIPS}
                    value={settings.clipCount}
                    onChange={(e) => set("clipCount", Math.max(1, Math.min(MAX_CLIPS, Number(e.target.value) || 1)))}
                    className="h-[38px] w-20"
                    aria-label="Custom clip count"
                  />
                )}
              </div>
              <p className="mt-2 text-xs text-subtle">
                The AI may return fewer if it can&apos;t find enough strong moments. Quality over quantity.
              </p>
            </div>

            <div>
              <Label>Target clip length</Label>
              <div className="mt-2 flex flex-wrap gap-2">
                {DURATIONS.map((d) => (
                  <Choice key={d} active={settings.clipDuration === d} onClick={() => set("clipDuration", d)} className="min-w-14">
                    {d}s
                  </Choice>
                ))}
              </div>
            </div>

            <div>
              <Label>Format</Label>
              <div className="mt-2 grid grid-cols-3 gap-2">
                {FORMATS.map((f) => (
                  <Choice key={f.value} active={settings.aspectRatio === f.value} onClick={() => set("aspectRatio", f.value)} className="flex flex-col items-center gap-1 py-3">
                    <f.icon className="size-5" />
                    <span className="font-medium">{f.label}</span>
                    <span className="hidden text-[11px] text-subtle sm:block">{f.hint}</span>
                  </Choice>
                ))}
              </div>
            </div>
          </Card>
        </div>

        <div className="space-y-6">
          <Card className="space-y-5 p-5 lg:sticky lg:top-20">
            <div className="space-y-1.5">
              <Label>Content type</Label>
              <Select
                aria-label="Content type"
                value={settings.category}
                onValueChange={(v) => set("category", v as ContentCategory)}
                options={Object.entries(CATEGORY_LABEL).map(([value, label]) => ({ value, label }))}
              />
              <p className="text-xs text-subtle">Changes what the AI looks for: clutch plays and fails for gaming, hot takes and advice for podcasts.</p>
            </div>
            <div className="space-y-1.5">
              <Label>Caption style</Label>
              <Select
                aria-label="Caption style"
                value={settings.captionStyleId}
                onValueChange={(v) => set("captionStyleId", v)}
                options={CAPTION_STYLES.map((s) => ({ value: s.id, label: s.name }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Spoken language</Label>
              <Select
                aria-label="Spoken language"
                value={settings.language}
                onValueChange={(v) => set("language", v)}
                options={[
                  { value: "auto", label: "Detect automatically" },
                  { value: "en", label: "English" },
                  { value: "es", label: "Spanish" },
                  { value: "pt", label: "Portuguese" },
                  { value: "fr", label: "French" },
                  { value: "de", label: "German" },
                  { value: "ja", label: "Japanese" },
                ]}
              />
            </div>


            <Button size="lg" className="w-full" disabled={!ready} loading={create.isPending || (uploadProgress != null && uploadProgress < 1)} onClick={submit}>
              <Sparkles /> Find viral clips
            </Button>
            {!ready && (
              <p className="text-center text-xs text-subtle">
                {tab === "youtube" && !validation ? "Check a video link to continue." : !file && needsUpload ? "Add a video file to continue." : ""}
              </p>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
