import { useState, useSyncExternalStore, type ReactNode } from "react";
import { Box, ChevronDown, FileCode, Folder, FolderOpen, Maximize, Minimize, PanelLeft, PanelRight, RefreshCw, MessagesSquare } from "lucide-react";
import { useI18n } from "@/i18n";
import type { ModuleRow, NotebookRow } from "@/lib/api";
import { CloudChat } from "./CloudChat";
import "./workspace.css";

type Props = {
  children: ReactNode; tools: ReactNode; revision: number; locked: boolean;
  notebooks: NotebookRow[]; modules: ModuleRow[]; current: string | null;
  openNotebook: (path: string) => void; openModule: (path: string) => void;
  refresh: () => void; cycleTheme: () => void;
};

type FileItem = { path: string; open: () => void; disabled: boolean };
function Files({ items, current, prefix = "" }: { items: FileItem[]; current: string | null; prefix?: string }) {
  const folders = new Map<string, FileItem[]>();
  const files: FileItem[] = [];
  for (const item of items) {
    const name = item.path.slice(prefix.length);
    if (!name.includes("/")) files.push(item);
    else {
      const folder = name.split("/")[0];
      if (!folders.has(folder)) folders.set(folder, []);
      folders.get(folder)!.push(item);
    }
  }
  return <>
    {[...folders].map(([name, group]) => <details key={name} open={current?.startsWith(prefix + name + "/")}>
      <summary><Folder />{name}</summary>
      <Files items={group} current={current} prefix={prefix + name + "/"} />
    </details>)}
    {files.map(file => <button key={file.path} title={file.path} disabled={file.disabled} onClick={file.open}
      aria-current={current === file.path ? "page" : undefined}>
      <FileCode /><span className="truncate">{file.path.slice(prefix.length)}</span>
    </button>)}
  </>;
}

function watchWidth(update: () => void) {
  window.addEventListener("resize", update);
  return () => window.removeEventListener("resize", update);
}

export function WorkspaceShell(props: Props) {
  const { t } = useI18n();
  const width = useSyncExternalStore(watchWidth, () => window.innerWidth);
  const [focus, setFocus] = useState(false);
  const [sidebar, setSidebar] = useState<boolean>();
  const [tree, setTree] = useState<boolean>();
  const [chatOnly, setChatOnly] = useState(false);
  const compact = width < 960;
  const chat = !focus && (!compact || chatOnly);
  const rail = chat && (sidebar ?? width >= 1220);
  const files = !focus && (tree ?? width >= 1160);
  const project = t("Local project");
  function openFile(path: string, open: (path: string) => void) {
    open(path);
    if (width < 1160) setTree(false);
  }
  const items = [
    ...props.notebooks.map(row => ({path: row.path, disabled: props.locked || !row.entry, open: () => openFile(row.path, props.openNotebook)})),
    ...props.modules.map(row => ({path: row.path, disabled: props.locked, open: () => openFile(row.path, props.openModule)})),
  ];
  return <div className="studio" data-rail={rail} data-chat={chat} data-only={chatOnly} data-files={files} data-focus={focus}>
    <div className="studio-top">
      {chat && !rail && <button title={t("Conversations")} onClick={() => setSidebar(true)}><PanelLeft /></button>}
      <span className="studio-org">SimpleCAD</span><span>/</span>
      <button className="studio-project" onClick={() => { setChatOnly(false); setTree(chatOnly || !files); }}><Folder />{project}<ChevronDown /></button>
      {!chat && <button data-testid="cloud-chat" onClick={() => setChatOnly(true)}><MessagesSquare />Agent</button>}
      {chatOnly && <button className="ml-auto" title={t("Show model")} onClick={() => setChatOnly(false)}><PanelRight />{t("Editor")}</button>}
    </div>
    <CloudChat revision={props.revision} project={project} cycleTheme={props.cycleTheme}
      collapse={() => setSidebar(false)} select={() => { if (width < 1220) setSidebar(false); }} />
    <div className="studio-tools @container">
      {!focus && <button aria-pressed={files} title={t("Project files")} aria-label={t("Project files")} onClick={() => setTree(!files)}><FolderOpen /></button>}
      <span className="studio-tab"><Box />{t("Editor")}</span>
      <div className="flex-1" />{props.tools}
      <button title={t(focus ? "Exit focus" : "Focus editor")} data-testid="focus-editor" onClick={() => setFocus(!focus)}>{focus ? <Minimize /> : <Maximize />}</button>
      {chat && <button title={t("Hide model")} onClick={() => setChatOnly(true)}><PanelRight /></button>}
    </div>
    <aside className="studio-files" aria-label={t("Project files")}>
      <div><FolderOpen />{project}<button className="ml-auto" title={t("Refresh files")} onClick={props.refresh}><RefreshCw /></button></div>
      <Files items={items} current={props.current} />
    </aside>
    <main className="studio-cad">{props.children}</main>
  </div>;
}
