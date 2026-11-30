"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleAlert, Moon, RotateCcw, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { toast } from "sonner";
import { API_MODE } from "@/lib/api";
import { resetDemoData } from "@/lib/api/demo";
import { useSystem } from "@/lib/api/hooks";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/controls";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";
import { PageHeader } from "@/components/app/bits";

type Theme = "dark" | "light";
const themeListeners = new Set<() => void>();

// The theme lives on <html data-theme>, which the root layout sets before paint.
function useTheme() {
  const theme = useSyncExternalStore<Theme>(
    (cb) => {
      themeListeners.add(cb);
      return () => themeListeners.delete(cb);
    },
    () => (document.documentElement.dataset.theme === "light" ? "light" : "dark"),
    () => "dark",
  );
  const apply = (t: Theme) => {
    if (t === "light") document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    try {
      localStorage.setItem("iclipper-theme", t);
    } catch {}
    themeListeners.forEach((cb) => cb());
  };
  return [theme, apply] as const;
}

export default function SettingsPage() {
  const [theme, setTheme] = useTheme();
  const qc = useQueryClient();

  return (
    <div className="max-w-3xl">
      <PageHeader title="Settings" description="Appearance and backend status." />
      <div className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Appearance</CardTitle>
            <CardDescription>Dark is the default. Your choice is saved in this browser.</CardDescription>
          </CardHeader>
          <CardContent>
            <Tabs value={theme} onValueChange={(v) => setTheme(v as Theme)}>
              <TabsList>
                <TabsTrigger value="dark">
                  <Moon /> Dark
                </TabsTrigger>
                <TabsTrigger value="light">
                  <Sun /> Light
                </TabsTrigger>
              </TabsList>
            </Tabs>
          </CardContent>
        </Card>

        <SystemCard />

        {API_MODE === "demo" && (
          <Card>
            <CardHeader>
              <CardTitle>Demo data</CardTitle>
              <CardDescription>Restore the sample projects and discard anything created in demo mode.</CardDescription>
            </CardHeader>
            <CardContent>
              <Button
                variant="secondary"
                onClick={() => {
                  resetDemoData();
                  qc.invalidateQueries();
                  toast.success("Demo data reset");
                }}
              >
                <RotateCcw /> Reset demo data
              </Button>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}

function StatusRow({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <div className="flex items-start gap-3 py-2.5">
      {ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" /> : <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" />}
      <div className="min-w-0">
        <p className="text-sm">{label}</p>
        <p className="break-all text-xs text-muted">{detail}</p>
      </div>
    </div>
  );
}

const noopSubscribe = () => () => {};

function SystemCard() {
  const { data: s, error, isLoading } = useSystem();
  // The app shell fetches the same query first, so data can already be cached while this
  // card hydrates. Render the server's placeholder until hydration has finished.
  const hydrated = useSyncExternalStore(noopSubscribe, () => true, () => false);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Backend</CardTitle>
        <CardDescription>Keys and switches live in apps/api/.env. Restart the API after changing them.</CardDescription>
      </CardHeader>
      <CardContent>
        {API_MODE === "demo" ? (
          <Badge>Demo mode: no backend connected</Badge>
        ) : !hydrated || isLoading ? (
          <p className="text-sm text-muted">Checking…</p>
        ) : error || !s ? (
          <p className="text-sm text-danger">The API isn&apos;t reachable.</p>
        ) : (
          <div className="divide-y divide-border">
            <StatusRow ok={s.ffmpegSource !== "missing"} label="FFmpeg" detail={s.ffmpegSource === "missing" ? "Not found. Install FFmpeg or imageio-ffmpeg." : `${s.ffmpegSource === "bundled" ? "Bundled" : "System"}: ${s.ffmpeg}`} />
            <StatusRow ok={s.youtubeApiKey} label="YouTube Data API key" detail={s.youtubeApiKey ? "Set. Full duration, privacy and live checks." : "Not set. Only basic checks via oEmbed. See .env.example for how to get one."} />
            <StatusRow ok label="Direct YouTube download" detail={s.youtubeMediaFetch ? "On. Only use it for videos you own or have permission to use." : "Off. YouTube imports ask for your copy of the file."} />
            <StatusRow
              ok={s.llmReady}
              label="AI moment detection"
              detail={s.llmReady ? `${s.llmLabel} (LLM_PROVIDER=${s.llmProvider})` : `${s.llmLabel}: API key missing. Add it to apps/api/.env and restart the API.`}
            />
            <StatusRow ok label="Transcription" detail={`Whisper runs locally (device: ${s.whisperDevice}; GPU used when available)`} />
            <StatusRow
              ok={s.renderEncoder !== "none"}
              label="Exporting"
              detail={
                s.renderEncoder === "h264_nvenc"
                  ? "Encodes on your NVIDIA GPU (NVENC)."
                  : s.renderEncoder === "libx264"
                    ? "Encodes on the CPU (x264). Set RENDER_ENCODER=auto with an NVIDIA GPU for faster exports."
                    : "Needs FFmpeg."
              }
            />
            <StatusRow
              ok={s.captionBurnIn}
              label="Burned-in captions"
              detail={s.captionBurnIn ? "Available (libass)." : "Your FFmpeg build has no libass, so exports can't include captions. Install a full FFmpeg build."}
            />
            <StatusRow ok={s.faceTracking} label="Auto reframe" detail={s.faceTracking ? "Face tracking ready (OpenCV)." : "OpenCV isn't installed: pip install -r requirements.txt"} />
            <StatusRow ok label="Music folder" detail={`${s.musicDir}. Audio files here show up in the studio.`} />
            <StatusRow ok label="Worker" detail={`${s.worker === "embedded" ? "Runs inside the API process" : "Separate process (python -m app.worker)"} · ${s.queuedJobs} job(s) queued or running`} />
            <StatusRow ok label="Data folder" detail={s.dataDir} />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
