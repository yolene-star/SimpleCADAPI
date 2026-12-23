import { useEffect, useMemo } from "react";
import { X } from "lucide-react";
import { ParamControl, type ParamMeta, type ParamValue } from "./ParamControl";
import type { ModuleState } from "./ModuleView";
import type { ModuleRow } from "@/lib/api";
import { createSettler, SETTLE_MS } from "@/lib/settle";
import { useI18n } from "@/i18n";

type Socket = {send: (message: Record<string, unknown>) => void} | null;
export function ModelParameters({ params, module, modules, socket, close, locked }: {
  params: ParamMeta[]; module: ModuleState | null; modules: ModuleRow[]; socket: Socket; close: () => void; locked: boolean;
}) {
  const { t } = useI18n();
  const notebookChanges = useMemo(() => createSettler<ParamValue>(SETTLE_MS, values => socket?.send({type: "param.set", values})), [socket]);
  const modulePath = module?.path;
  const moduleChanges = useMemo(() => createSettler<ParamValue>(SETTLE_MS, values => socket?.send({type: "module.param", path: modulePath, values})), [socket, modulePath]);
  useEffect(() => () => notebookChanges.cancel(), [notebookChanges]);
  useEffect(() => () => moduleChanges.cancel(), [moduleChanges]);
  const forward = (isModule: boolean) => (id: string, value: ParamValue, now = false) => {
    const changes = isModule ? moduleChanges : notebookChanges;
    changes.push(id, value);
    if (now) changes.flush();
  };
  const groups = new Map<string, ParamMeta[]>();
  for (const param of params) {
    const key = param.group || t("Model parameters");
    groups.set(key, [...(groups.get(key) ?? []), param]);
  }
  const changed = params.filter(p => p.modified).map(p => p.id);
  return <aside className="studio-parameters" aria-label={t("Model parameters")} data-testid="model-parameters" onKeyDown={e => {
    if (e.key === "Escape") {e.stopPropagation(); close();}
  }}>
    <header className="flex items-center justify-between gap-2"><strong>{t("Model parameters")}</strong><button aria-label={t("Close model parameters")} onClick={close}><X size={16}/></button></header>
    <div className="min-h-0 overflow-y-auto overscroll-contain px-3 pt-3 pb-1">
    <fieldset disabled={locked} className="grid min-w-0 gap-4">
      {[...groups].map(([group, rows]) => <section key={group} className="grid gap-3"><strong className="text-xs text-muted-foreground">{group}</strong>
        {rows.map(param => <ParamControl key={param.id} param={param} editable forwardParam={forward(false)}/>)}</section>)}
      {!params.length && <p className="text-xs text-muted-foreground">{t("No adjustable parameters in this notebook.")}</p>}
      {!!changed.length && <div className="flex gap-3 text-xs"><button onClick={() => socket?.send({type: "param.revert", names: changed})}>{t("revert")}</button>
        <button className="text-focus" onClick={() => socket?.send({type: "param.commit", names: changed})}>{t("write to source")}</button></div>}
      {!!modules.length && <label className="grid gap-2 text-xs">{t("Module parameters")}<select aria-label={t("Module parameters")} className="min-w-0 rounded border border-input bg-background p-1"
        value={module?.path ?? ""} onChange={e => {moduleChanges.flush(); socket?.send({type: "module.open", path: e.target.value});}}>
        <option value="" disabled>{t("Choose a module")}</option>{modules.map(m => <option key={m.path} value={m.path}>{m.path}</option>)}</select></label>}
      {module && <section className="grid gap-3"><strong className="truncate text-xs">{module.path}</strong>
        {module.params.map(param => <ParamControl key={module.path + param.id} param={param} editable forwardParam={forward(true)}/>)}
        {!module.params.length && <p className="text-xs text-muted-foreground">{t("No adjustable parameters in this module.")}</p>}
      </section>}
    </fieldset>
    </div>
  </aside>;
}
