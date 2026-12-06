"use client";

import { AlertTriangle, ArrowLeft, AudioLines, Captions, Check, Crop, Download, ExternalLink, FileText, Loader2, Palette, RefreshCw, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, TRIM_PAD, type AspectRatio, type Clip, type ClipEditState } from "@/lib/api";
import { useClip, useClips, useMusic, useSystem, useUpdateClip } from "@/lib/api/hooks";
import { CAPTION_FONTS } from "@/lib/caption-fonts";
import { CAPTION_STYLES, getCaptionStyle } from "@/lib/caption-styles";
import { cn, formatDuration, formatTimestamp } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Select, Slider, Switch, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/controls";
import { Card, Input, Label, Skeleton, Textarea } from "@/components/ui/primitives";
import { EmptyState, ScoreRing } from "@/components/app/bits";
import { groupWords } from "@/components/app/caption-overlay";
import { ClipPlayer, type ClipPlayerHandle } from "@/components/app/clip-player";
import { Timeline } from "@/components/app/timeline";
import { exportLabel, isExporting, useDownloadClip, useOpenInConcat, useRegenerateClip } from "@/components/app/clip-actions";

const COLORS = ["#ffffff", "#facc15", "#22d3ee", "#4ade80", "#f472b6", "#a78bfa", "#fb923c"];

function Row({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <div className="flex items-center justify-between gap-4 py-2">
      <div>
        <p className="text-sm">{label}</p>
        {hint && <p className="text-xs text-subtle">{hint}</p>}
      </div>
      {children}
    </div>
  );
}

function Swatches({ value, onChange, label }: { value: string; onChange: (c: string) => void; label: string }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label={label}>
      {COLORS.map((c) => (
        <button
          key={c}
          role="radio"
          aria-checked={value === c}
          aria-label={c}
          onClick={() => onChange(c)}
          className={cn("size-6 rounded-full ring-offset-2 ring-offset-surface transition-transform hover:scale-110", value === c && "ring-2 ring-primary")}
          style={{ background: c }}
        />
      ))}
      <label className="relative size-6 cursor-pointer overflow-hidden rounded-full border border-border bg-[conic-gradient(red,yellow,lime,cyan,blue,magenta,red)]" aria-label="Custom color">
        <input type="color" value={value} onChange={(e) => onChange(e.target.value)} className="absolute inset-0 opacity-0" />
      </label>
    </div>
  );
}

function CaptionEditor({ clip, edit, update, onSeek }: { clip: Clip; edit: ClipEditState; update: (p: Partial<ClipEditState>) => void; onSeek: (t: number) => void }) {
  const style = getCaptionStyle(edit.captionStyleId);
  const groups = useMemo(() => groupWords(clip.words, style.wordsPerLine, edit.wordOverrides), [clip.words, style.wordsPerLine, edit.wordOverrides]);
  const visible = groups.filter((g) => g.end >= edit.trimStart && g.start <= edit.trimEnd);

  const commit = (indexes: number[], value: string) => {
    const tokens = value.trim().split(/\s+/);
    const overrides = { ...edit.wordOverrides };
    indexes.forEach((idx, i) => {
      const last = i === indexes.length - 1;
      overrides[idx] = last ? tokens.slice(i).join(" ") : (tokens[i] ?? "");
    });
    update({ wordOverrides: overrides });
  };

  return (
    <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1 scrollbar-thin">
      {visible.map((g) => (
        <div key={g.start} className="flex items-center gap-2">
          <button onClick={() => onSeek(g.start)} className="w-12 shrink-0 font-mono text-[10px] text-subtle hover:text-primary">
            {formatTimestamp(g.start)}
          </button>
          <Input
            key={g.words.map((w) => w.w).join(" ")}
            defaultValue={g.words.map((w) => w.w).join(" ")}
            onBlur={(e) => commit(g.words.map((w) => w.index), e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            className="h-8 text-xs"
            aria-label={`Caption at ${formatTimestamp(g.start)}`}
          />
        </div>
      ))}
    </div>
  );
}

export function Studio() {
  const { id: projectId, clipId } = useParams<{ id: string; clipId: string }>();
  const { data: clip, error, isLoading } = useClip(clipId);
  const { data: siblings } = useClips(projectId, "score");

  if (isLoading) return <Skeleton className="h-[70vh]" />;
  if (error || !clip)
    return (
      <EmptyState
        icon={<AlertTriangle />}
        title="Clip not found"
        description={error instanceof ApiError ? error.message : "It may have been deleted."}
        action={
          <Button asChild variant="secondary">
            <Link href={`/projects/${projectId}`}>Back to results</Link>
          </Button>
        }
      />
    );

  // Keyed by clip so switching clips starts a fresh editor from server state.
  return <StudioEditor key={clip.id} clip={clip} projectId={projectId} siblings={siblings ?? []} />;
}

function StudioEditor({ clip, projectId, siblings }: { clip: Clip; projectId: string; siblings: Clip[] }) {
  const { mutate: saveClip } = useUpdateClip();
  const dl = useDownloadClip();
  const regen = useRegenerateClip();
  const concat = useOpenInConcat();
  const { data: tracks } = useMusic();
  const { data: system } = useSystem();
  const player = useRef<ClipPlayerHandle>(null);

  const [edit, setEdit] = useState<ClipEditState>(clip.edit);
  const [meta, setMeta] = useState({ title: clip.title, caption: clip.caption, hashtags: clip.hashtags.join(" ") });
  const [time, setTime] = useState(clip.edit.trimStart);
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving" | "error">("saved");

  const update = useCallback((patch: Partial<ClipEditState>) => {
    setEdit((e) => ({ ...e, ...patch }));
    setSaveState("dirty");
  }, []);

  const patch = useCallback(
    () => ({ edit, title: meta.title, caption: meta.caption, hashtags: meta.hashtags.split(/\s+/).filter(Boolean) }),
    [edit, meta],
  );

  // Debounced autosave.
  useEffect(() => {
    if (saveState !== "dirty") return;
    const t = setTimeout(() => {
      setSaveState("saving");
      saveClip({ id: clip.id, patch: patch() }, { onSuccess: () => setSaveState("saved"), onError: () => setSaveState("error") });
    }, 800);
    return () => clearTimeout(t);
  }, [saveState, patch, clip.id, saveClip]);

  // Concat gets the clip as it is on the server, so unsaved edits go first.
  const openInConcat = () => {
    if (saveState === "saved") return concat.open(clip);
    setSaveState("saving");
    saveClip(
      { id: clip.id, patch: patch() },
      {
        onSuccess: (saved) => {
          setSaveState("saved");
          concat.open(saved);
        },
        onError: () => setSaveState("error"),
      },
    );
  };

  // Export what's on screen: save pending edits first, then render.
  const exportClip = () => {
    if (saveState === "saved") return dl.download(clip);
    setSaveState("saving");
    saveClip(
      { id: clip.id, patch: patch() },
      {
        onSuccess: (saved) => {
          setSaveState("saved");
          dl.download(saved);
        },
        onError: () => setSaveState("error"),
      },
    );
  };

  // Space toggles playback (outside text inputs).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (e.code !== "Space" || tag === "INPUT" || tag === "TEXTAREA" || (e.target as HTMLElement).isContentEditable) return;
      e.preventDefault();
      const v = document.querySelector<HTMLVideoElement>("[data-studio] video");
      if (v) (v.paused ? v.play() : v.pause())?.catch?.(() => {});
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const onTime = useCallback((t: number) => setTime(t), []);

  const bounds: [number, number] = [
    Math.max(clip.previewBase, clip.start - TRIM_PAD, 0),
    Math.min(clip.previewBase + clip.previewDuration, clip.end + TRIM_PAD),
  ];
  const duration = edit.trimEnd - edit.trimStart;
  const setMetaField = (k: keyof typeof meta, v: string) => {
    setMeta({ ...meta, [k]: v });
    setSaveState("dirty");
  };

  return (
    <div data-studio className="space-y-4">
      {/* top bar */}
      <div className="flex flex-wrap items-center gap-3">
        <Button asChild variant="ghost" size="icon-sm" aria-label="Back to results">
          <Link href={`/projects/${projectId}`}>
            <ArrowLeft />
          </Link>
        </Button>
        <ScoreRing score={clip.score} size={36} />
        <div className="min-w-0 flex-1">
          <h1 className="truncate font-semibold">{meta.title}</h1>
          <p className="font-mono text-xs text-muted">
            {formatTimestamp(edit.trimStart)} → {formatTimestamp(edit.trimEnd)} · {formatDuration(duration)}
          </p>
        </div>
        <div className="flex w-full items-center justify-end gap-3 sm:w-auto">
          <span className="mr-auto flex items-center gap-1.5 text-xs text-subtle sm:mr-0" aria-live="polite">
            {saveState === "saving" || saveState === "dirty" ? (
              <>
                <Loader2 className="size-3.5 animate-spin" /> Saving
              </>
            ) : saveState === "error" ? (
              <span className="text-danger">Couldn&apos;t save</span>
            ) : (
              <>
                <Check className="size-3.5 text-success" /> Saved
              </>
            )}
          </span>
          <Button variant="ghost" size="sm" loading={regen.pending} onClick={() => regen.regenerate(clip)}>
            <RefreshCw /> Regenerate
          </Button>
          <Button variant="secondary" size="sm" loading={concat.pending} onClick={openInConcat} title="Finish this clip by hand in Concat">
            <ExternalLink /> Open in Concat
          </Button>
          <Button size="sm" loading={dl.pending || isExporting(clip)} onClick={exportClip}>
            {!isExporting(clip) && <Download />} {exportLabel(clip)}
          </Button>
        </div>
      </div>
      {clip.renderStatus === "failed" && clip.renderError && (
        <p className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">Export failed: {clip.renderError}</p>
      )}

      <div className="grid gap-4 xl:grid-cols-[220px_1fr_360px] lg:grid-cols-[1fr_340px]">
        {/* clip rail */}
        <Card className="hidden max-h-[calc(100vh-11rem)] overflow-y-auto p-2 scrollbar-thin xl:block">
          <p className="px-2 pb-2 pt-1 text-xs font-medium text-subtle">Clips in this project</p>
          {siblings.map((c) => (
            <Link
              key={c.id}
              href={`/projects/${projectId}/studio/${c.id}`}
              className={cn("flex items-center gap-2 rounded-lg p-2 text-xs transition-colors", c.id === clip.id ? "bg-surface-3" : "hover:bg-surface-2")}
            >
              <ScoreRing score={c.score} size={30} />
              <span className="line-clamp-2">{c.title}</span>
            </Link>
          ))}
        </Card>

        {/* stage */}
        <div className="min-w-0 space-y-4">
          <Card className="grid place-items-center bg-[radial-gradient(circle_at_center,var(--surface-2),var(--surface))] p-4 sm:p-6">
            <ClipPlayer ref={player} clip={clip} edit={edit} src={api.clipPreviewUrl(clip)} onTime={onTime} maxHeight="58vh" className="w-full" />
          </Card>
          <Card className="p-4">
            <Timeline
              bounds={bounds}
              aiRange={[clip.start, clip.end]}
              trim={[edit.trimStart, edit.trimEnd]}
              time={time}
              words={clip.words}
              onTrim={([a, b]) => {
                update({ trimStart: a, trimEnd: b });
                if (time < a || time > b) player.current?.seek(a);
              }}
              onSeek={(t) => player.current?.seek(t)}
            />
            <div className="mt-3 flex justify-end">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  update({ trimStart: clip.start, trimEnd: clip.end });
                  player.current?.seek(clip.start);
                }}
              >
                <RotateCcw /> Reset to AI cut
              </Button>
            </div>
          </Card>
        </div>

        {/* inspector */}
        <Card className="min-w-0 p-4">
          <Tabs defaultValue="captions">
            <TabsList className="grid w-full grid-cols-5">
              <TabsTrigger value="captions" aria-label="Captions">
                <Captions />
              </TabsTrigger>
              <TabsTrigger value="format" aria-label="Format">
                <Crop />
              </TabsTrigger>
              <TabsTrigger value="audio" aria-label="Audio">
                <AudioLines />
              </TabsTrigger>
              <TabsTrigger value="brand" aria-label="Branding">
                <Palette />
              </TabsTrigger>
              <TabsTrigger value="details" aria-label="Details">
                <FileText />
              </TabsTrigger>
            </TabsList>

            <TabsContent value="captions" className="mt-4 space-y-4">
              <Row label="Show captions">
                <Switch checked={edit.captionsEnabled} onCheckedChange={(v) => update({ captionsEnabled: v })} aria-label="Show captions" />
              </Row>
              <div>
                <Label>Style</Label>
                <div className="mt-2 grid grid-cols-3 gap-2">
                  {CAPTION_STYLES.map((s) => {
                    return (
                      <button
                        key={s.id}
                        onClick={() => update({ captionStyleId: s.id, highlightColor: s.highlightColor, captionColor: s.color })}
                        className={cn(
                          "relative flex h-16 flex-col items-center justify-center gap-1 rounded-lg border bg-black text-[11px] transition-all disabled:cursor-not-allowed disabled:opacity-50",
                          edit.captionStyleId === s.id ? "border-primary ring-1 ring-primary" : "border-border hover:border-border-strong",
                        )}
                      >
                        <span
                          style={{
                            fontFamily: s.fontFamily,
                            fontWeight: s.fontWeight,
                            textTransform: s.uppercase ? "uppercase" : "none",
                            color: s.color,
                            WebkitTextStroke: s.strokeWidth ? `1px ${s.strokeColor}` : undefined,
                            fontSize: 13,
                          }}
                        >
                          Go{" "}
                          <span style={{ color: s.highlightColor, background: s.boxColor, borderRadius: 3, padding: s.boxColor ? "0 2px" : 0 }}>viral</span>
                        </span>
                        <span className="text-white/60">{s.name}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="space-y-1.5">
                <Label>Font</Label>
                <Select aria-label="Font" value={edit.fontFamily} onValueChange={(v) => update({ fontFamily: v })} options={CAPTION_FONTS.map((f) => ({ value: f, label: f }))} />
              </div>
              <div>
                <div className="flex justify-between">
                  <Label>Size</Label>
                  <span className="font-mono text-xs text-subtle">{edit.captionSize}px</span>
                </div>
                <Slider className="mt-2" min={36} max={110} step={2} value={[edit.captionSize]} onValueChange={([v]) => update({ captionSize: v })} aria-label="Caption size" />
              </div>
              <div className="space-y-1.5">
                <Label>Position</Label>
                <Tabs value={edit.captionPosition} onValueChange={(v) => update({ captionPosition: v as ClipEditState["captionPosition"] })}>
                  <TabsList className="grid w-full grid-cols-3">
                    <TabsTrigger value="top">Top</TabsTrigger>
                    <TabsTrigger value="middle">Middle</TabsTrigger>
                    <TabsTrigger value="bottom">Bottom</TabsTrigger>
                  </TabsList>
                </Tabs>
              </div>
              <div className="space-y-2">
                <Label>Text color</Label>
                <Swatches label="Text color" value={edit.captionColor} onChange={(c) => update({ captionColor: c })} />
              </div>
              <div className="space-y-2">
                <Label>Highlight color</Label>
                <Swatches label="Highlight color" value={edit.highlightColor} onChange={(c) => update({ highlightColor: c })} />
              </div>
              <Row label="Emojis" hint="Shows in the preview; not burned into exports yet">
                <Switch checked={edit.emojis} onCheckedChange={(v) => update({ emojis: v })} aria-label="Emojis" />
              </Row>
              <div className="space-y-2">
                <Label>Edit caption text</Label>
                <CaptionEditor clip={clip} edit={edit} update={update} onSeek={(t) => player.current?.seek(t)} />
              </div>
            </TabsContent>

            <TabsContent value="format" className="mt-4 space-y-4">
              <div className="space-y-1.5">
                <Label>Aspect ratio</Label>
                <Tabs value={edit.aspectRatio} onValueChange={(v) => update({ aspectRatio: v as AspectRatio })}>
                  <TabsList className="grid w-full grid-cols-3">
                    <TabsTrigger value="9:16">9:16</TabsTrigger>
                    <TabsTrigger value="1:1">1:1</TabsTrigger>
                    <TabsTrigger value="16:9">16:9</TabsTrigger>
                  </TabsList>
                </Tabs>
              </div>
              <Row label="Auto reframe" hint="Follows the active speaker using face tracking">
                <Switch checked={edit.autoReframe} onCheckedChange={(v) => update({ autoReframe: v })} aria-label="Auto reframe" />
              </Row>
              <div className={cn(edit.autoReframe && "opacity-50")}>
                <div className="flex justify-between">
                  <Label>Manual crop position</Label>
                  <span className="font-mono text-xs text-subtle">{Math.round(edit.cropX * 100)}%</span>
                </div>
                <Slider
                  className="mt-2"
                  min={0}
                  max={1}
                  step={0.01}
                  disabled={edit.autoReframe || edit.aspectRatio === "16:9"}
                  value={[edit.cropX]}
                  onValueChange={([v]) => update({ cropX: v })}
                  aria-label="Crop position"
                />
                <p className="mt-2 text-xs text-subtle">
                  {edit.aspectRatio === "16:9" ? "Landscape keeps the full frame." : "Turn off auto reframe to pick the crop yourself."}
                </p>
              </div>
            </TabsContent>

            <TabsContent value="audio" className="mt-4 space-y-4">
              <Row label="Mute original audio">
                <Switch checked={edit.muted} onCheckedChange={(v) => update({ muted: v })} aria-label="Mute" />
              </Row>
              <div className={cn(edit.muted && "opacity-50")}>
                <div className="flex justify-between">
                  <Label>Volume</Label>
                  <span className="font-mono text-xs text-subtle">{Math.round(edit.volume * 100)}%</span>
                </div>
                <Slider className="mt-2" min={0} max={2} step={0.05} disabled={edit.muted} value={[edit.volume]} onValueChange={([v]) => update({ volume: v })} aria-label="Volume" />
                <p className="mt-1 text-xs text-subtle">The preview caps at 100%. Boost above that is applied in the export.</p>
              </div>
              <Row label="Normalize loudness" hint="EBU R128 at −14 LUFS, the platform target">
                <Switch checked={edit.normalizeAudio} onCheckedChange={(v) => update({ normalizeAudio: v })} aria-label="Normalize loudness" />
              </Row>
              <div className="space-y-1.5">
                <Label>Background music</Label>
                <Select
                  aria-label="Background music"
                  value={edit.musicTrackId ?? "none"}
                  onValueChange={(v) => update({ musicTrackId: v === "none" ? null : v })}
                  options={[{ value: "none", label: "No music" }, ...(tracks ?? []).map((t) => ({ value: t.id, label: t.name }))]}
                />
                <p className="text-xs text-subtle">
                  {tracks?.length
                    ? "Mixed under the voice in the export. The preview plays without it."
                    : `Put audio files (MP3, M4A, WAV…) in ${system?.musicDir ?? "storage/music"} and they show up here.`}
                </p>
              </div>
              {edit.musicTrackId && (
                <div>
                  <div className="flex justify-between">
                    <Label>Music volume</Label>
                    <span className="font-mono text-xs text-subtle">{Math.round(edit.musicVolume * 100)}%</span>
                  </div>
                  <Slider className="mt-2" min={0} max={0.6} step={0.01} value={[edit.musicVolume]} onValueChange={([v]) => update({ musicVolume: v })} aria-label="Music volume" />
                </div>
              )}
            </TabsContent>

            <TabsContent value="brand" className="mt-4 space-y-2">
              <Row label="Progress bar">
                <Switch checked={edit.progressBar} onCheckedChange={(v) => update({ progressBar: v })} aria-label="Progress bar" />
              </Row>
              <Row label="Watermark" hint="Small IClippEr tag in the corner">
                <Switch checked={edit.watermark} onCheckedChange={(v) => update({ watermark: v })} aria-label="Watermark" />
              </Row>
              <div className="rounded-xl border border-dashed border-border p-4 text-xs text-muted">
                <p className="font-medium text-foreground">Logo, intro &amp; outro</p>
                <p className="mt-1">Your own logo and intro/outro cards aren&apos;t supported yet.</p>
              </div>
            </TabsContent>

            <TabsContent value="details" className="mt-4 space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="clip-title">Title</Label>
                <Input id="clip-title" value={meta.title} onChange={(e) => setMetaField("title", e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="clip-caption">Post caption</Label>
                <Textarea id="clip-caption" value={meta.caption} onChange={(e) => setMetaField("caption", e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="clip-tags">Hashtags</Label>
                <Input id="clip-tags" value={meta.hashtags} onChange={(e) => setMetaField("hashtags", e.target.value)} />
              </div>
              <div className="rounded-xl bg-surface-2 p-3 text-xs text-muted">
                <p className="mb-1 font-medium text-foreground">Why it was picked</p>
                {clip.reason}
              </div>
            </TabsContent>
          </Tabs>
        </Card>
      </div>
    </div>
  );
}
