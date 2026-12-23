import type { SceneView } from "@/scene/scene-view";
import { createPortal } from "react-dom";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { History as HistoryIcon, LoaderCircle, ClipboardCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { CheckSummary, ComparisonDetails } from "@/components/comparison/ComparisonDetails";
import { InspectionView } from "@/components/inspection/InspectionView";
import type { Snapshot } from "@/components/inspection/model";
import { useI18n } from "@/i18n";
import { historyCommand, previewBytes, versionName, versionUrl, type Comparison, type History, type Version } from "@/lib/history";
import { HistoryPanel } from "./HistoryPanel";

export type LiveReview = { name: string; view: React.RefObject<SceneView | null>; exploded?: boolean };
type Request = { data: History; a: Version; b?: Version; restore?: () => void } | LiveReview;

async function snapshot(signal: AbortSignal, v?: Version, name = ""): Promise<Snapshot> {
  const bytes = await previewBytes(v ? versionUrl(v.id, "preview") : "/api/preview/latest", signal);
  return {
    id: v?.id ?? "current", name: v ? versionName(v) : name, bytes,
    ground: v?.check?.ground,
  };
}

/** Keep both inspection and diff read-only. A slow boolean calculation never delays displaying the two models. */
export function Inspect({ request, onClose, toolsOpen, onHideTools, revision }: {
  revision?: number; request: Request; onClose: () => void; toolsOpen?: boolean; onHideTools?: () => void;
}) {
  const { t } = useI18n();
  const live = "name" in request;
  const host = document.getElementById(live ? "live-inspection" : "studio-inspection")!;
  const layer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const previous = document.activeElement;
    if (!host.closest("[inert]")) layer.current?.focus();
    return () => { if (previous instanceof HTMLElement && layer.current?.contains(document.activeElement)) previous.focus(); };
  }, []);
  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector(".studio-scrim, dialog[open]")) return;
      event.preventDefault();
      onClose();
    }
    if (!live) host.addEventListener("dismiss", onClose);
    document.addEventListener("keydown", escape);
    return () => {
      host.removeEventListener("dismiss", onClose);
      document.removeEventListener("keydown", escape);
    };
  }, [host, live, onClose]);
  const [models, setModels] = useState<{ left: Snapshot; right?: Snapshot }>();
  const [report, setReport] = useState<Comparison>();
  const [meshes, setMeshes] = useState<Partial<Record<"added" | "removed" | "common", ArrayBuffer>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      if ("name" in request) {
        const left = await snapshot(signal, undefined, request.name);
        if (!signal.aborted) setModels({ left });
        return;
      }
      const { a, b, data } = request;
      const [left, right] = await Promise.all([snapshot(signal, a), b ? snapshot(signal, b) : undefined]);
      if (signal.aborted) return;
      setModels({ left, right });
      if (!b) return;
      const result = await historyCommand<Comparison>(data, "history/compare", { left: a.id, right: b.id }, "POST", signal);
      if (signal.aborted) return;
      setReport(result);
      const entries = await Promise.all(Object.entries(result.meshes ?? {}).filter(([, url]) => !!url)
        .map(async ([key, url]) => [key, await previewBytes(url, signal)] as const));
      if (!signal.aborted && entries.length) setMeshes(Object.fromEntries(entries));
    }
    void load().catch(err => { if (!signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [request, revision]);

  function render(content: React.ReactNode) {
    return createPortal(<div className="studio-inspection" ref={layer} tabIndex={-1} role="dialog"
      aria-label={t("Model inspection")}>{content}</div>, host);
  }
  if (!models) return render(
    <div className="m-auto max-w-lg p-4">
      <div className="flex items-center gap-2">
        {error ? <span role="alert" className="text-fail">{error}</span> : <><LoaderCircle className="size-4 animate-spin" />{t("Loading preview…")}</>}
        <Button size="sm" variant="outline" onClick={onClose}>{t("Close")}</Button>
      </div>
    </div>
  );
  const details = models.right ? <ComparisonDetails report={report} error={error} /> : "a" in request ? (
    <div className="flex shrink-0 flex-wrap items-center gap-3 border-t px-3 py-2 text-[11px]">
      <strong>{t("Read-only preview")}</strong>
      <CheckSummary check={request.a.check} />
      <Button className="ml-auto" size="sm" variant="outline" onClick={() => { onClose(); request.restore?.(); }}>
        {t("Continue from here")}
      </Button>
    </div>
  ) : undefined;
  return render(
    <InspectionView toolsOpen={toolsOpen} onHideTools={onHideTools} view={live ? request.view : undefined} initiallyExploded={"name" in request && request.exploded} left={models.left} right={models.right} onClose={onClose} details={details}
      parts={report?.geometry?.parts} geometry={meshes} />
  );
}

export function HistoryTools({ onReview, toolsOpen, onHistory, notebook, revision, pending, hasPreview, locked }: {
  onReview: () => void;
  onHistory: () => void;
  toolsOpen: boolean;
  notebook: string | null;
  revision: number;
  pending: boolean;
  hasPreview: boolean;
  locked: boolean;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [request, setRequest] = useState<Request>();
  return (
    <>
      <Button variant="ghost" className="shrink-0 px-1.5" size="sm" disabled={locked || !notebook} title={t("Design history")} aria-label={t("Design history")}
        aria-expanded={open} onClick={() => { if (!document.querySelector('.studio-history[aria-busy="true"]')) { onHistory(); setOpen(!open); } }} data-testid="history-open">
        <HistoryIcon /><span className="hidden @[360px]:inline">{t("History")}</span>
      </Button>
      <Button variant="ghost" className="shrink-0 px-1.5" size="sm" disabled={locked || !notebook || !hasPreview} title={t("Inspect model")} aria-label={t("Inspect model")}
        aria-expanded={toolsOpen} onClick={onReview} data-testid="inspect-open">
        <ClipboardCheck /><span className="hidden @[360px]:inline">{t("Inspect")}</span>
      </Button>
      {open && <HistoryPanel revision={revision} pending={pending} onClose={() => setOpen(false)}
        onInspect={(data, a, b, restore) => setRequest({ data, a, b, restore })} />}
      {request && <Inspect request={request} onClose={() => setRequest(undefined)} />}
    </>
  );
}
