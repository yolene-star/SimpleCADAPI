import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Box3 } from "three";
import { getDisplayStyle, subscribeDisplayStyle } from "@/scene/display-style";
import { LoaderCircle, Maximize2, RotateCcw, X } from "lucide-react";
import { useI18n } from "@/i18n";
import { Button } from "@/components/ui/button";
import { bodies } from "@/components/inspection/model";
import { createPane } from "@/components/inspection/renderer";
import { previewBytes, versionName, versionUrl, type Version } from "@/lib/history";
import { SnapshotCache } from "./SnapshotCache";

const wide = () => window.matchMedia("(min-width: 48rem)");
function watchWidth(update: () => void) {
  const query = wide();
  query.addEventListener("change", update);
  return () => query.removeEventListener("change", update);
}

type Props = {
  version: Version;
  busy: boolean;
  onRestore: () => void;
  onInspect: () => void;
  onClose: () => void;
};

export function QuickPreview({ version, busy, onRestore, onInspect, onClose }: Props) {
  const { t } = useI18n();
  const enabled = useSyncExternalStore(watchWidth, () => wide().matches);
  const display = useSyncExternalStore(subscribeDisplayStyle, getDisplayStyle);
  const canvas = useRef<HTMLCanvasElement>(null);
  const pane = useRef<ReturnType<typeof createPane> | null>(null);
  const bounds = useRef(new Box3());
  const [cache] = useState(() => new SnapshotCache());
  const [shown, setShown] = useState("");
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const id = version.id;
  const ready = shown === id && !error;

  useEffect(() => () => {
    pane.current?.dispose();
    pane.current = null;
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    let frame = 0;
    setShown("");
    setError("");
    async function show() {
      const bytes = cache.get(id) ?? await previewBytes(versionUrl(id, "preview"), signal);
      if (signal.aborted || !canvas.current) return;
      const parts = bodies(bytes);
      cache.put(id, bytes);
      const view = pane.current ??= createPane(canvas.current, [], () => {}, () => {});
      view.replace(parts.map(body => ({ body, side: "left", status: "unchanged" })));
      view.update(({body}) => ({
        visible: true, selected: false, tinted: false, color: body.color,
        alpha: body.alpha, appearance: body.appearance,
      }), null, display);
      bounds.current.makeEmpty();
      for (const part of parts) bounds.current.union(part.bounds);
      view.fit(bounds.current);
      // The renderer queues its draw first. Never enable Restore on the preceding frame.
      frame = requestAnimationFrame(() => { if (!signal.aborted) setShown(id); });
    }
    void show().catch(e => { if (!signal.aborted) setError(String(e)); });
    return () => { controller.abort(); cancelAnimationFrame(frame); };
  }, [id, cache, enabled, retry, display]);

  if (!enabled) return null;
  return <section className="flex min-w-0 flex-1 flex-col border-l border-border/50 text-xs" inert={busy} data-testid="quick-preview"
    data-shown={ready ? id : ""} aria-busy={!ready && !error}>
    <header className="flex flex-wrap items-center gap-2 px-3 py-2">
      <strong>{t("Read-only preview")}</strong>
      <span className="min-w-0 flex-1 truncate text-name" title={id}>{version.branch} / {versionName(version)}</span>
      <Button size="sm" variant="ghost" disabled={!ready} onClick={() => pane.current?.fit(bounds.current)} title={t("Fit view")}><RotateCcw /></Button>
      <Button size="sm" variant="outline" disabled={!ready} onClick={onInspect}><Maximize2 />{t("Open full preview")}</Button>
      <Button size="icon" variant="ghost" aria-label={t("Close preview")} onClick={onClose}><X /></Button>
    </header>
    <div className="relative min-h-0 flex-1 bg-card">
      <canvas ref={canvas} className="absolute inset-0 size-full" aria-label={versionName(version)} />
      {!ready && <div className="absolute inset-0 flex items-center justify-center gap-2 bg-card p-4">
        {error ? <><span role="alert" className="break-all text-fail">{error}</span>
          <Button size="sm" onClick={() => setRetry(n => n + 1)}>{t("Retry")}</Button></>
        : <><LoaderCircle className="size-4 animate-spin" />{t("Loading preview…")}</>}
      </div>}
    </div>
    <footer className="flex flex-wrap items-center gap-3 p-3">
      <div className="flex max-h-24 min-w-0 flex-1 flex-wrap gap-x-4 gap-y-1 overflow-auto">
        {Object.entries(version.params).map(([key,value]) => <span key={key} className="break-all">{key} <b>{String(value)}</b></span>)}
      </div>
      <Button size="sm" disabled={!ready} onClick={onRestore}>{t("Continue from here")}</Button>
    </footer>
  </section>;
}
