import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { ArrowLeft, Box, Check, Copy, FileCode, Folder, Maximize2, Minimize2, PanelLeft, RefreshCw } from "lucide-react";
import { useI18n } from "@/i18n";
import type { ModuleRow, NotebookRow } from "@/lib/api";
import type { AnnotationTarget } from "./ModelAnnotation";
import { CloudChat } from "./CloudChat";
import "./workspace.css";

type Files = {
  notebooks: NotebookRow[]; modules: ModuleRow[]; current: string | null;
  openNotebook: (path: string) => void; openModule: (path: string) => void;
  refresh: () => void; locked: boolean;
};

export function FilePicker(props: Files & { source: string }) {
  const [copied, setCopied] = useState(false);
  const { t } = useI18n();
  return <>
    <Folder size={16} />
    <select aria-label={t("Project files")} className="min-w-0 max-w-[60%] truncate bg-background text-[13px]"
      value={props.current ?? ""} disabled={props.locked}
      onChange={({target}) => {
        if (props.modules.some(m => m.path === target.value)) props.openModule(target.value);
        else props.openNotebook(target.value);
      }}>
      {!props.current && <option value="" disabled>{t("Project files")}</option>}
      {props.notebooks.map(n => <option key={n.path} disabled={!n.entry} value={n.path}>{n.path}</option>)}
      {props.modules.map(m => <option key={m.path} value={m.path}>{m.path}</option>)}
    </select>
    <button disabled={props.locked || !props.source} title={t("Copy cell code")} aria-label={t("Copy cell code")} onClick={async () => {
      try {
        await navigator.clipboard.writeText(props.source);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      } catch { window.prompt(t("Copy cell code"), props.source); }
    }}>{copied ? <Check size={15} /> : <Copy size={15} />}</button>
    <button title={t("Refresh files")} aria-label={t("Refresh files")} onClick={props.refresh}><RefreshCw size={15} /></button>
  </>;
}

function watchWidth(update: () => void) {
  window.addEventListener("resize", update);
  return () => window.removeEventListener("resize", update);
}

export function WorkspaceShell(props: {
  annotationTarget: React.RefObject<AnnotationTarget | null>;
  exitReview: () => void;
  children: ReactNode; revision: number; code: boolean; setCode: (code: boolean) => void;
  files: Files; cycleTheme: () => void; locked: boolean;
}) {
  const { t } = useI18n();
  const width = useSyncExternalStore(watchWidth, () => window.innerWidth);
  const compact = width <= 1020, phone = width <= 760;
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [full, setFull] = useState(false);
  const [mobileWork, setMobileWork] = useState(false);
  const [size, setSize] = useState<number>();
  const grip = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!compact || (phone ? mobileWork : full)) setDrawer(false); }, [compact, phone, full, mobileWork]);
  const rail = compact ? drawer : !collapsed;
  const focused = phone ? mobileWork : full;
  const project = t("Local project");
  const {files, code, setCode, exitReview} = props;
  const paths = [...files.notebooks.filter(n => n.entry), ...files.modules].map(f => f.path);

  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (!drawer && document.querySelector("dialog[open], [role=dialog]")) return;
      if (drawer) setDrawer(false);
      else if (!props.locked) { setMobileWork(false); setFull(false); }
    }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [drawer, props.locked]);
  useEffect(() => { if (phone && !mobileWork) exitReview(); }, [phone, mobileWork, exitReview]);
  function selectWorkspace() {
    exitReview();
    setDrawer(false);
    document.getElementById("studio-inspection")?.dispatchEvent(new Event("dismiss"));
  }
  function openFile(path: string) {
    selectWorkspace();
    if (files.locked) return;
    if (files.modules.some(m => m.path === path)) files.openModule(path);
    else files.openNotebook(path);
    setCode(true);
    if (phone) setMobileWork(true);
  }
  function resize(next: number) {
    setSize(Math.max(330, Math.min(width * .48, next)));
  }
  return <div className="studio" data-rail={rail} data-focus={focused} data-code={code}
    style={size && !compact ? {gridTemplateColumns: focused ? undefined : `var(--rail) min(${size}px,48vw) minmax(0,1fr)`} : undefined}>
    {compact && drawer && <button className="studio-scrim" aria-label={t("Close")} onClick={() => setDrawer(false)} />}
    <CloudChat annotationTarget={props.annotationTarget} revision={props.revision} project={project} cycleTheme={props.cycleTheme}
      rail={rail} toggleRail={() => compact ? setDrawer(!drawer) : setCollapsed(!collapsed)}
      select={selectWorkspace} paths={paths} openFile={openFile} currentFile={files.current}
      locked={files.locked} showWork={() => { setCode(false); setMobileWork(true); }} />
    <main className="studio-cad" inert={phone && !mobileWork}>
      <div ref={grip} className="studio-grip" role="separator" tabIndex={0} aria-label={t("Resize conversation")}
        aria-orientation="vertical" aria-valuemin={330} aria-valuemax={Math.floor(width*.48)}
        aria-valuenow={Math.round(Math.min(size ?? Math.max(356, Math.min(630,width*.32)),width*.48))}
        onDoubleClick={() => setSize(undefined)}
        onKeyDown={e => {
          if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
            e.preventDefault();
            resize((document.getElementById("agent-workspace")?.clientWidth ?? 356) + (e.key === "ArrowLeft" ? -20 : 20));
          }
        }}
        onPointerDown={e => e.currentTarget.setPointerCapture(e.pointerId)}
        onPointerMove={e => {
          if (grip.current?.hasPointerCapture(e.pointerId)) resize(e.clientX - (document.getElementById("agent-workspace")?.getBoundingClientRect().left ?? 0));
        }} />
      <div className="studio-tabs">
        {phone && <button disabled={props.locked} aria-label={t("Conversations")} title={t("Conversations")} onClick={() => setMobileWork(false)}><ArrowLeft /></button>}
        <div role="tablist" aria-label={t("Editor")} onKeyDown={e => {
          if (!props.locked && ["ArrowRight","ArrowLeft"].includes(e.key)) {
            e.preventDefault(); setCode(!code); document.getElementById(code ? "model-tab" : "code-tab")?.focus();
          }
        }}>
          <button id="model-tab" role="tab" aria-selected={!code} aria-controls="viewport" tabIndex={code ? -1 : 0}
            onClick={() => setCode(false)}><Box />{t("Model preview")}</button>
          <button id="code-tab" role="tab" aria-selected={code} aria-controls="browser" tabIndex={code ? 0 : -1}
            disabled={props.locked} onClick={() => setCode(true)}><FileCode />{t("Source code")}</button>
        </div>
        {!phone && <button className="ml-auto" title={t(full ? "Exit focus" : "Focus editor")} data-testid="focus-editor"
          aria-label={t(full ? "Exit focus" : "Focus editor")} onClick={() => setFull(!full)}>{full ? <Minimize2 /> : <Maximize2 />}</button>}
      </div>
      {props.children}
    </main>
    <div className="studio-review">
      {!focused && !rail && <button className="studio-nav-toggle" aria-label={t("Conversations")}
        title={t("Conversations")} onClick={() => compact ? setDrawer(true) : setCollapsed(false)}><PanelLeft size={17} /></button>}
      <div id="studio-inspection" />
    </div>
  </div>;
}
