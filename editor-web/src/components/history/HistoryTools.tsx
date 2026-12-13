import { useEffect, useState } from "react";
import { History as HistoryIcon, LoaderCircle, Maximize2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { CheckSummary, ComparisonDetails } from "@/components/comparison/ComparisonDetails";
import { InspectionView } from "@/components/inspection/InspectionView";
import type { Snapshot } from "@/components/inspection/model";
import { useI18n } from "@/i18n";
import { historyCommand, previewBytes, versionName, versionUrl, type Comparison, type History, type Version } from "@/lib/history";
import { HistoryPanel } from "./HistoryPanel";

type Request = { data: History; a: Version; b?: Version; restore?: () => void } | { name: string };

async function snapshot(signal: AbortSignal, v?: Version, name = ""): Promise<Snapshot> {
  const bytes = await previewBytes(v ? versionUrl(v.id, "preview") : "/api/preview/latest", signal);
  return {
    id: v?.id ?? "current", name: v ? versionName(v) : name, bytes,
    explode: v?.check?.explode, ground: v?.check?.ground,
  };
}

/** Keep both inspection and diff read-only. A slow boolean calculation never delays displaying the two models. */
function Inspect({ request, onClose }: { request: Request; onClose: () => void }) {
  const { t } = useI18n();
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
  }, [request]);

  const [loadingDialog, setLoadingDialog] = useState<HTMLDialogElement | null>(null);
  useEffect(() => {
    if (loadingDialog) loadingDialog.showModal();
    return () => loadingDialog?.close();
  }, [loadingDialog]);
  if (!models) return (
    <dialog ref={setLoadingDialog} onCancel={onClose} className="m-auto max-w-lg border-2 bg-background p-4 text-foreground backdrop:bg-black/25">
      <div className="flex items-center gap-2">
        {error ? <span role="alert" className="text-fail">{error}</span> : <><LoaderCircle className="size-4 animate-spin" />{t("Loading preview…")}</>}
        <Button size="sm" variant="outline" onClick={onClose}>{t("Close")}</Button>
      </div>
    </dialog>
  );
  const details = models.right ? <ComparisonDetails report={report} error={error} /> : "a" in request ? (
    <div className="flex shrink-0 flex-wrap items-center gap-3 border-t-2 px-3 py-2 text-[11px]">
      <strong>{t("Read-only preview")}</strong>
      <CheckSummary check={request.a.check} />
      <Button className="ml-auto" size="sm" variant="outline" onClick={() => { onClose(); request.restore?.(); }}>
        {t("Continue from here")}
      </Button>
    </div>
  ) : undefined;
  return (
    <InspectionView left={models.left} right={models.right} onClose={onClose} details={details}
      parts={report?.geometry?.parts} geometry={meshes} />
  );
}

export function HistoryTools({ notebook, revision, pending, hasPreview, locked }: {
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
        onClick={() => setOpen(true)} data-testid="history-open">
        <HistoryIcon /><span className="hidden @[360px]:inline">{t("History")}</span>
      </Button>
      <Button variant="ghost" className="shrink-0 px-1.5" size="sm" disabled={locked || !notebook || !hasPreview} title={t("Inspect model")} aria-label={t("Inspect model")}
        onClick={() => setRequest({ name: notebook! })} data-testid="inspect-open">
        <Maximize2 /><span className="hidden @[360px]:inline">{t("Inspect")}</span>
      </Button>
      {open && <HistoryPanel revision={revision} pending={pending} onClose={() => setOpen(false)}
        onInspect={(data, a, b, restore) => setRequest({ data, a, b, restore })} />}
      {request && <Inspect request={request} onClose={() => setRequest(undefined)} />}
    </>
  );
}
