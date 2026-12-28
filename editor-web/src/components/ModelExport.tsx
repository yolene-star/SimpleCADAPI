import * as Dialog from "@radix-ui/react-dialog";
import { Box, Download, FileArchive, LoaderCircle, Package } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { projectFetch } from "@/lib/project";

const formats = {
  step: { extension: "step", mime: "model/step" },
  scadpkg: { extension: "scadpkg", mime: "application/octet-stream" },
  sources: { extension: "zip", mime: "application/zip" },
};
type Format = keyof typeof formats;

export function ModelExport({ notebook, revision }: {
  notebook: string | null;
  revision: number | null;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<Format>();
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const disabled = !notebook || revision === null;

  function toggle(next: boolean) {
    request.current?.abort();
    request.current = null;
    setBusy(undefined);
    setError("");
    setOpen(next);
  }
  useEffect(() => () => request.current?.abort(), []);

  async function download(format: Format) {
    if (disabled || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(format);
    setError("");
    try {
      const response = await projectFetch("/api/history/export", {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notebook, revision, format }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(response.status === 409
          ? t("The model changed. Wait for a successful run and try again.")
          : body?.error || t("Unable to export this model."));
      }
      const file = await response.blob();
      if (!file.size || file.type.split(";")[0] !== formats[format].mime) {
        throw new Error(t("Unable to export this model."));
      }
      if (controller.signal.aborted) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = notebook.split("/").pop()!.replace(/\.py$/i, "") + "." + formats[format].extension;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      toggle(false);
    } catch (err) {
      if (controller.signal.aborted) return;
      request.current = null;
      setBusy(undefined);
      setError(err instanceof Error ? err.message : t("Unable to export this model."));
    }
  }

  const options = [
    { id: "step", icon: Box, name: "STEP", detail: t("Static geometry for other CAD tools") },
    { id: "scadpkg", icon: Package, name: "SimpleCAD", detail: t("Native model package (.scadpkg)") },
    { id: "sources", icon: FileArchive, name: t("Source ZIP"), detail: t("Editable notebook and dependencies") },
  ] as const;
  return <Dialog.Root modal={false} open={open} onOpenChange={toggle}>
    <Dialog.Trigger asChild>
      <Button variant="ghost" size="sm" data-testid="model-export" disabled={disabled}
        title={t("Export model")} aria-label={t("Export model")}>
        <Download /><span className="hidden @[610px]:inline">{t("Export")}</span>
      </Button>
    </Dialog.Trigger>
    <Dialog.Content className="studio-export studio-float" aria-describedby={undefined}>
      <Dialog.Title className="px-2 py-1 text-xs text-muted-foreground">{t("Export model")}</Dialog.Title>
      {options.map(({id, icon: Icon, name, detail}) =>
        <button key={id} type="button" aria-disabled={!!busy} data-format={id} onClick={() => void download(id)}>
          {busy === id ? <LoaderCircle size={16} className="animate-spin" /> : <Icon size={16} />}
          <span><strong>{name}</strong><small>{detail}</small></span>
        </button>)}
      {busy && <p role="status">{t("Preparing download…")}</p>}
      {error && <p role="alert" className="text-fail">{error}</p>}
    </Dialog.Content>
  </Dialog.Root>;
}
