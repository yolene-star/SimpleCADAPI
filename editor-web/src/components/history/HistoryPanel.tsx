import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, GitBranch, GitCompare, GitFork, History as HistoryIcon, LoaderCircle, Maximize2, Pencil, Search, Star, X } from "lucide-react";

import { useI18n } from "@/i18n";
import { Button } from "@/components/ui/button";
import { QuickPreview } from "./QuickPreview";
import { CheckSummary } from "@/components/comparison/ComparisonDetails";
import { branchRows, getHistory, historyCommand, timeline, toggleCompare, versionName, versionSubject, versionUrl, type History, type Version } from "@/lib/history";
import { cn } from "@/lib/utils";

const field = "min-w-0 rounded-md bg-muted px-2 py-1 outline-none focus-visible:ring-2 focus-visible:ring-focus";
type Action =
  | { type: "save" | "rename"; name: string }
  | { type: "branch" | "note" | "restore"; version: Version }
  | { type: "switch"; name: string };

function timestamp(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" });
}

export function HistoryPanel({ revision, pending, onClose, onInspect }: {
  revision: number;
  pending: boolean;
  onClose: () => void;
  onInspect: (data: History, a: Version, b?: Version, restore?: () => void) => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<History>();
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [tree, setTree] = useState(false);
  const [folded, setFolded] = useState(new Set<string>());
  const [expanded, setExpanded] = useState<string>();
  const [selected, setSelected] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [named, setNamed] = useState(false);
  const [form, setForm] = useState<{ action: Action; base: History; extra?: string[] }>();
  const [value, setValue] = useState("");

  useEffect(() => {
    dialog.current?.focus();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    getHistory(controller.signal).then(setData).catch(error => {
      if (!controller.signal.aborted) setFailure(error.message);
    });
    return () => controller.abort();
  }, [revision, refresh]);

  const versionsById = new Map(data?.versions.map(v => [v.id, v]));
  const current = data?.current ? versionsById.get(data.current) : undefined;
  const picked = selected.flatMap(id => data?.versions.find(v => v.id === id) ?? []);
  const needle = query.trim().toLowerCase();
  const visible = data ? (tree
    ? branchRows(data.versions, needle || named ? new Set() : folded)
    : timeline(data.versions, data.current).map(version => ({ version, depth: 0, children: 0, fork: false })))
    .filter(({ version: v }) => !named || v.kind === "named")
    .map(row => ({ ...row, subject: versionSubject(row.version, versionsById.get(row.version.parent ?? "")) }))
    .filter(({ version: v, subject }) => !needle ||
      [v.name, v.summary, v.id, v.branch, v.source, subject].some(field => field?.toLowerCase().includes(needle))) : [];
  const backups = data?.versions.filter(v => v.kind === "backup") ?? [];

  const titles = {
    save: t("Save version"), branch: t("Create branch"), rename: t("Rename branch"),
    note: t("Design notes"), restore: t("Restore version"), switch: t("Switch branch"),
  };
  function ask(action: Action) {
    setFailure("");
    setValue(action.type === "note" ? action.version.summary : action.type === "rename" ? action.name : "");
    setForm({ action, base: data! });
  }

  async function execute() {
    if (!form || busy || pending) return;
    const { action, base, extra } = form;
    const name = value.trim();
    setFailure("");
    setBusy(action.type === "save" ? t("Checking and exporting STEP…") : t("Updating history…"));
    try {
      const command = () => {
        switch (action.type) {
          case "save": return historyCommand(base, "history/save", { name });
          case "branch": return historyCommand(base, "branches", { name, id: action.version.id, confirm: !!extra });
          case "switch": return historyCommand(base, "branches/switch", { name: action.name, confirm: !!extra });
          case "restore": return historyCommand(base, "history/restore", { id: action.version.id, confirm: !!extra });
          case "rename": return historyCommand(base, "branches", { name: action.name, newName: name }, "PATCH");
          case "note": return historyCommand(base, "history/annotate", { id: action.version.id, summary: name });
        }
      };
      const result = await command();
      if (result.confirmFiles?.length) {
        setForm({ ...form, extra: result.confirmFiles });
        return;
      }
      setForm(undefined);
      if (["restore", "switch", "branch"].includes(action.type)) {
        setSelected([]);
        setExpanded(undefined);
        setNamed(false);
        setQuery("");
        setFolded(new Set());
        setTree(true);
      }
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy("");
      setRefresh(n => n + 1);
    }
  }

  async function check(v: Version) {
    setBusy(t("Checking geometry…"));
    setFailure("");
    try {
      await historyCommand(data!, "inspection/check", { id: v.id });
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setRefresh(n => n + 1);
      setBusy("");
    }
  }

  const alert = failure && <p role="alert" className="max-h-28 overflow-auto border-b p-3 text-fail wrap-anywhere">{failure}</p>;
  const progress = busy && <p role="status" className="flex items-center gap-2 border-b p-3 text-name"><LoaderCircle className="size-4 animate-spin" />{busy}</p>;
  const action = form?.action;
  const needsName = action && ["branch", "save", "rename"].includes(action.type);
  const restoring = action && ["restore", "switch", "branch"].includes(action.type);
  useEffect(() => {
    if (expanded) dialog.current?.querySelector<HTMLElement>(`article[data-version="${CSS.escape(expanded)}"] button[data-version-title]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [expanded]);
  const previewVersion = visible.find(row => row.version.id === expanded)?.version;
  const close = () => {
    if (busy) return;
    if (form) { setForm(undefined); setFailure(""); }
    else onClose();
  };
  useEffect(() => {
    const el = dialog.current!;
    function dismiss(event: PointerEvent) {
      const target = event.target;
      if (busy || form || !(target instanceof Element) || el.contains(target)
        || target.closest('[data-testid="history-open"]') || document.querySelector(".studio-inspection")) return;
      onClose();
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector(".studio-inspection")
        || el.closest("[inert]")) return;
      event.preventDefault();
      close();
      if (!form && !busy) document.querySelector<HTMLButtonElement>('[data-testid="history-open"]')?.focus();
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", escape, true);
    };
  }, [busy, form, onClose]);
  return (
    <div role="dialog" tabIndex={-1} ref={dialog} data-testid="history-panel" aria-label={t("Design history")}
      className="studio-history" aria-busy={!!busy}>
      <div className="studio-history-list" inert={!!form}>
        <header className="flex h-11 shrink-0 items-center gap-2 px-3">
          <HistoryIcon size={16} /><h2 className="font-bold">{t("Design history")}</h2>
          <span className="ml-auto truncate text-name" title={data?.notebook}>{data?.notebook}</span>
          <Button variant="ghost" size="icon" disabled={!!busy} aria-label={t("Close history")} onClick={close}><X /></Button>
        </header>
        {!form && alert}
        {!form && progress}
        {!data && (failure
          ? <Button variant="outline" className="m-3" onClick={() => { setFailure(""); setRefresh(n => n + 1); }}>{t("Retry")}</Button>
          : <p className="p-4">{t("Loading history…")}</p>)}
        {data && <>
          <fieldset disabled={!!busy} className="flex flex-col gap-2 px-3 pb-3">
            <div className="flex items-center gap-1">
              <GitBranch size={14} />
              <select className={cn(field, "h-7 flex-1 py-0")} value={data.branch} disabled={!data.branches.length}
                aria-label={t("Switch branch")} onChange={e => ask({ type: "switch", name: e.target.value })}>
                {data.branches.map(branch => <option key={branch.name} value={branch.name}>{branch.name}</option>)}
              </select>
              <Button size="icon" variant="ghost" title={titles.rename} aria-label={titles.rename} disabled={!current}
                onClick={() => ask({ type: "rename", name: data.branch })}><Pencil /></Button>
              <Button size="icon" variant="outline" title={titles.branch} aria-label={titles.branch} disabled={!current}
                onClick={() => ask({ type: "branch", version: current! })}><GitFork /></Button>
              <Button size="sm" disabled={pending || !current} onClick={() => ask({ type: "save", name: "" })}><Star />{titles.save}</Button>
            </div>
            <div className="flex items-center gap-1">
              <Button size="sm" variant={!tree ? "secondary" : "ghost"} aria-pressed={!tree} onClick={() => setTree(false)}>{t("Timeline")}</Button>
              <Button size="sm" variant={tree ? "secondary" : "ghost"} aria-pressed={tree} onClick={() => setTree(true)}>{t("Version tree")}</Button>
              <label className="ml-auto flex cursor-pointer items-center gap-1"><input type="checkbox" checked={named} onChange={e => setNamed(e.target.checked)} />{t("Named only")}</label>
            </div>
            <label className="flex items-center gap-2 rounded-md bg-muted px-2 text-muted-foreground focus-within:ring-2 focus-within:ring-focus">
              <Search size={14} /><input type="search" className="h-7 min-w-0 flex-1 bg-transparent text-foreground outline-none"
                placeholder={t("Search names, branches or summaries")} aria-label={t("Search history")}
                value={query} onChange={e => setQuery(e.target.value)} />
            </label>
          </fieldset>
          <div className="min-h-0 flex-1 overflow-y-auto px-2">
            {!visible.length && <p className="p-5 text-muted-foreground">{current ? t("No matching versions") : t("Run a complete model to start its history.")}</p>}
            {visible.map(({ version: v, depth, children, fork, subject }) => {
              const active = v.id === data.current;
              const side = selected.indexOf(v.id);
              const label = versionName(v);
              const preview = () => onInspect(data, v, undefined, () => ask({ type: "restore", version: v }));
              return (
                <article key={v.id} style={{ marginLeft: Math.min(5, depth) * 13 }} data-version={v.id}
                  className={cn("relative rounded-md px-2 py-2", expanded === v.id || active ? "bg-muted" : "hover:bg-muted/50")}>
                  <div className="flex items-center gap-1.5">
                    {tree && children > 0 ? (
                      <button className="shrink-0 text-muted-foreground hover:text-name" aria-expanded={!folded.has(v.id)}
                        aria-label={t("Toggle descendants")} onClick={() => {
                          setFolded(prev => { const next = new Set(prev); if (next.has(v.id)) next.delete(v.id); else next.add(v.id); return next; });
                        }}>{folded.has(v.id) ? <ChevronRight size={15} /> : <ChevronDown size={15} />}</button>
                    ) : fork ? <GitBranch className="shrink-0" size={15} /> : (
                      <span className={cn("mx-1 size-2 shrink-0 rounded-full", active ? "bg-name" : "bg-input")} />
                    )}
                    <button className="min-w-0 flex-1 text-left hover:text-name" aria-expanded={expanded === v.id}
                      data-version-title title={v.id} onClick={() => setExpanded(expanded === v.id ? undefined : v.id)}>
                      <span className="flex items-center gap-1 font-semibold">
                        {v.kind === "named" && <Star size={12} className="shrink-0 fill-current text-focus" />}
                        <span className="shrink-0 font-mono text-xs">{v.id.slice(0, 8)}</span>
                        <span className="shrink-0 text-muted-foreground" aria-hidden="true">·</span>
                        <span className="min-w-0 truncate" title={subject}>{subject}</span>
                        {active && <span className="shrink-0 text-xs text-name">{t("Current")}</span>}
                        <ChevronDown className={cn("shrink-0 text-muted-foreground", expanded === v.id && "rotate-180")} size={12} />
                      </span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {v.name && <strong>{v.name} · </strong>}{v.branch} · {timestamp(v.created)}
                      </span>
                    </button>
                    <Button variant="ghost" size="icon" className="h-9 w-12 shrink-0 p-0" disabled={!!busy}
                      aria-label={t("Preview {{version}}", { version: label })} title={t("Read-only preview")} onClick={preview}>
                      {v.thumbnail ? <img loading="lazy" alt="" className="size-full object-contain" src={versionUrl(v.id, "thumbnail")} /> : <Maximize2 />}
                    </Button>
                    <Button size="icon" variant={side >= 0 ? "default" : "outline"} className="shrink-0" aria-pressed={side >= 0}
                      title={t("Select for comparison")} aria-label={t("Compare {{version}}", { version: label })}
                      disabled={side < 0 && selected.length === 2} onClick={() => setSelected(ids => toggleCompare(ids, v.id))}>
                      {side >= 0 ? (side === 0 ? "A" : "B") : <GitCompare />}
                    </Button>
                  </div>
                  {expanded === v.id && (
                    <fieldset disabled={!!busy} className="ml-5 mt-2 space-y-2 text-xs">
                      <p className="break-all text-muted-foreground">{v.id} · {v.source}</p>
                      {v.session && <p className="break-all">{t("Linked conversation")} · {v.session} {v.message && " / " + v.message}</p>}
                      <p className="whitespace-pre-wrap wrap-anywhere">{v.summary || subject}</p>
                      <CheckSummary check={v.check} />
                      <details>
                        <summary className="cursor-pointer">{t("Parameters")} ({Object.keys(v.params).length})</summary>
                        {Object.entries(v.params).map(([k, value]) => <p className="break-all" key={k}>{k} = {String(value)}</p>)}
                      </details>
                      <div className="flex flex-wrap gap-1">
                        <Button size="sm" onClick={preview}>{t("Preview")}</Button>
                        <Button size="sm" variant="outline" onClick={() => ask({ type: "restore", version: v })}>{t("Restore")}</Button>
                        <Button size="sm" variant="outline" onClick={() => ask({ type: "branch", version: v })}>{titles.branch}</Button>
                        <Button size="sm" variant="ghost" onClick={() => ask({ type: "note", version: v })}>{titles.note}</Button>
                        <Button size="sm" variant="ghost" onClick={() => void check(v)}>{t("Check geometry")}</Button>
                        <Button size="sm" variant="ghost" asChild><a download href={versionUrl(v.id, "sources")}>{t("Sources")}</a></Button>
                        {v.kind === "named" && <Button size="sm" variant="ghost" asChild><a download href={versionUrl(v.id, "step")}>STEP</a></Button>}
                      </div>
                    </fieldset>
                  )}
                </article>
              );
            })}
            {backups.length > 0 && <details className="border-b p-3">
              <summary className="cursor-pointer">{t("Draft backups")} ({backups.length})</summary>
              {backups.map(v => <a key={v.id} className="block py-1 text-name underline" href={versionUrl(v.id, "sources")} download>
                {timestamp(v.created)} · {t("Sources")} (ZIP)
              </a>)}
            </details>}
            {data.events.length > 0 && <details className="border-b p-3">
              <summary className="cursor-pointer">{t("Failed runs")} ({data.events.length})</summary>
              {data.events.map((evt, i) => <p key={i} className="mt-2 wrap-anywhere text-fail">{timestamp(evt.created)} · {evt.error}</p>)}
            </details>}
          </div>
          <footer className="flex items-center gap-1 bg-muted/40 p-3">
            <span className="min-w-0 flex-1 truncate text-xs" title={picked.map(versionName).join(" → ")}>
              {picked.length ? picked.map(versionName).join(" → ") : t("Choose two versions to compare")}
            </span>
            {selected.length > 0 && <Button variant="ghost" size="icon" aria-label={t("Clear comparison")} onClick={() => setSelected([])}><X /></Button>}
            <Button disabled={!!busy || picked.length !== 2} size="sm" onClick={() => onInspect(data, picked[0], picked[1])}>
              <GitCompare />{t("Compare")}
            </Button>
          </footer>
        </>}
      </div>
      {data && previewVersion && <QuickPreview version={previewVersion} busy={!!busy || !!form}
        onClose={() => setExpanded(undefined)}
        onInspect={() => onInspect(data, previewVersion, undefined, () => ask({ type: "restore", version: previewVersion }))}
        onRestore={() => ask({ type: "restore", version: previewVersion })} />}
      {form && action && (
        <div className="absolute inset-0 z-10 flex items-center bg-overlay p-4" onKeyDown={event => event.stopPropagation()}>
          <form className="mx-auto max-h-full w-full max-w-[420px] space-y-3 overflow-auto rounded-xl bg-background p-4 shadow-lg"
            onSubmit={event => { event.preventDefault(); void execute(); }}>
            <h3 className="font-bold">{titles[action.type]}</h3>
            {"version" in action && <p className="break-all text-name">{versionName(action.version)}</p>}
            {action.type === "switch" && <p className="break-all text-name">{action.name}</p>}
            {restoring && <p>{t("This reloads source files and parameters. Your current edits will be backed up. Editing an earlier version starts a new branch.")}</p>}
            {form.extra ? (
              <div className="space-y-1 text-focus"><strong>{t("Confirm replacing these additional files")}</strong>
                {form.extra.map(f => <p key={f} className="break-all">{f}</p>)}</div>
            ) : needsName ? (
              <input autoFocus required className={cn(field, "w-full")} disabled={!!busy} value={value}
                aria-label={t("Name")} placeholder={t("Name")} onChange={event => setValue(event.target.value)} />
            ) : action.type === "note" ? (
              <textarea autoFocus rows={5} className={cn(field, "w-full")} aria-label={titles.note} disabled={!!busy}
                value={value} onChange={event => setValue(event.target.value)} />
            ) : null}
            {pending && <p className="text-focus">{t("Waiting for edits to finish…")}</p>}
            {alert}
            {progress}
            <div className="flex justify-end gap-2">
              <Button size="sm" type="button" variant="outline" disabled={!!busy} onClick={close}>{t("Cancel")}</Button>
              <Button size="sm" type="submit" disabled={!!busy || pending || (needsName && !value.trim())}>{t("Confirm")}</Button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
