import { projectId, projectKey, switchProject, type Project } from "@/lib/project";
import { useImperativeHandle, useEffect, useRef, useState } from "react";
import { ArrowUp, MessageSquareText, X, Box, ChevronDown, Copy, FileCode, Folder, FolderPlus, GitBranch, ImagePlus, Monitor, Moon, PanelLeft, Pin, Plus, RefreshCw, Search, SquarePen } from "lucide-react";
import { useI18n } from "@/i18n";
import { Button } from "@/components/ui/button";
import { getHistory, historyCommand, versionName, type History } from "@/lib/history";
import { loadCatalog, modelFields, type Catalog, cloud, messageText, readMessages, streamReply, type Message, type Thread } from "@/lib/physpace";
import type { Annotation, AnnotationTarget } from "./ModelAnnotation";

function MarkdownText({text}: {text: string}) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const safeUrl = (value: string) => /^(https?:\/\/|mailto:)/i.test(value.trim()) ? value.trim() : "";
  const splitCells = (value: string) => {
    const source = value.trim().replace(/^\|/, "").replace(/\|$/, "");
    const cells: string[] = []; let current = ""; let escaped = false;
    for (const char of source) {
      if (char === "|" && !escaped) { cells.push(current.trim()); current = ""; continue; }
      if (char === "\\" && !escaped) { escaped = true; current += char; continue; }
      current += char; escaped = false;
    }
    cells.push(current.trim());
    return cells;
  };
  const inline = (value: string, keyPrefix = "inline"): React.ReactNode[] => {
    const result: React.ReactNode[] = []; let plain = ""; let index = 0;
    const flush = () => { if (plain) { result.push(plain); plain = ""; } };
    const push = (node: React.ReactNode) => { flush(); result.push(node); };
    while (index < value.length) {
      if (value[index] === "\\" && /[\\`*_[\]{}()#+.!|>-]/.test(value[index + 1] ?? "")) {
        plain += value[index + 1]; index += 2; continue;
      }
      if (value.startsWith("  \n", index) || value.startsWith("\\\n", index)) {
        push(<br key={`${keyPrefix}-br-${index}`} />); index += value.startsWith("  \n", index) ? 3 : 2; continue;
      }
      if (value[index] === "\n") { push(<br key={`${keyPrefix}-br-${index}`} />); index++; continue; }
      const code = value.slice(index).match(/^`([^`\n]+)`/);
      if (code) { push(<code key={`${keyPrefix}-code-${index}`}>{code[1]}</code>); index += code[0].length; continue; }
      const image = value.slice(index).match(/^!\[([^\]]*)\]\(([^\s)]+)(?:\s+"([^"]*)")?\)/);
      if (image) {
        const url = safeUrl(image[2]);
        if (url) push(<img key={`${keyPrefix}-img-${index}`} src={url} alt={image[1]} title={image[3]} />);
        else plain += image[0];
        index += image[0].length; continue;
      }
      const link = value.slice(index).match(/^\[([^\]]+)\]\(([^\s)]+)(?:\s+"([^"]*)")?\)/);
      if (link) {
        const url = safeUrl(link[2]);
        if (url) push(<a key={`${keyPrefix}-link-${index}`} href={url} title={link[3]} target="_blank" rel="noreferrer">{inline(link[1], `${keyPrefix}-link`)}</a>);
        else plain += link[0];
        index += link[0].length; continue;
      }
      const auto = value.slice(index).match(/^<(https?:\/\/[^ >]+|mailto:[^ >]+)>/i);
      if (auto) { push(<a key={`${keyPrefix}-auto-${index}`} href={auto[1]} target="_blank" rel="noreferrer">{auto[1]}</a>); index += auto[0].length; continue; }
      const strong = value.slice(index).match(/^(\*\*|__)(?=\S)(.+?)(?<=\S)\1/);
      if (strong) { push(<strong key={`${keyPrefix}-strong-${index}`}>{inline(strong[2], `${keyPrefix}-strong`)}</strong>); index += strong[0].length; continue; }
      const strike = value.slice(index).match(/^~~(?=\S)(.+?)(?<=\S)~~/);
      if (strike) { push(<del key={`${keyPrefix}-del-${index}`}>{inline(strike[1], `${keyPrefix}-del`)}</del>); index += strike[0].length; continue; }
      const emphasis = value.slice(index).match(/^(\*|_)(?=\S)(.+?)(?<=\S)\1/);
      if (emphasis) { push(<em key={`${keyPrefix}-em-${index}`}>{inline(emphasis[2], `${keyPrefix}-em`)}</em>); index += emphasis[0].length; continue; }
      plain += value[index]; index++;
    }
    flush(); return result;
  };
  const isTableSeparator = (line: string) => splitCells(line).length > 0 && splitCells(line).every(cell => /^:?-{1,}:?$/.test(cell));
  const table = (header: string, separator: string, body: string[], key: string) => {
    const headers = splitCells(header); const rules = splitCells(separator);
    const align = (cell: string): "left" | "center" | "right" | undefined => cell.startsWith(":") && cell.endsWith(":") ? "center" : cell.endsWith(":") ? "right" : cell.startsWith(":") ? "left" : undefined;
    return <table key={key}><thead><tr>{headers.map((cell, i) => <th key={i} style={{textAlign: align(rules[i] ?? "")}}>{inline(cell, `${key}-h-${i}`)}</th>)}</tr></thead><tbody>{body.map((row, r) => <tr key={r}>{splitCells(row).map((cell, i) => <td key={i} style={{textAlign: align(rules[i] ?? "")}}>{inline(cell, `${key}-r-${r}-${i}`)}</td>)}</tr>)}</tbody></table>;
  };
  const renderBlocks = (source: string[], prefix = "block"): React.ReactNode[] => {
    const blocks: React.ReactNode[] = []; let i = 0;
    while (i < source.length) {
      const line = source[i]; if (!line.trim()) { i++; continue; }
      const fence = line.match(/^\s*(```+|~~~+)(.*)$/);
      if (fence) {
        const marker = fence[1][0]; const language = fence[2].trim(); const content: string[] = []; i++;
        while (i < source.length && !new RegExp(`^\\s*${marker}{3,}\\s*$`).test(source[i])) content.push(source[i++]);
        if (i < source.length) i++;
        blocks.push(<pre key={`${prefix}-${i}`} data-language={language || undefined}><code>{content.join("\n")}</code></pre>); continue;
      }
      const heading = line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
      if (heading) { const Tag = (`h${heading[1].length}`) as React.ElementType; blocks.push(<Tag key={`${prefix}-${i}`}>{inline(heading[2], `${prefix}-h-${i}`)}</Tag>); i++; continue; }
      if (/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) { blocks.push(<hr key={`${prefix}-${i}`} />); i++; continue; }
      if (i + 1 < source.length && line.includes("|") && isTableSeparator(source[i + 1])) {
        const body: string[] = []; i += 2; while (i < source.length && source[i].trim() && source[i].includes("|")) body.push(source[i++]);
        blocks.push(table(line, source[i - body.length - 1], body, `${prefix}-table-${i}`)); continue;
      }
      if (/^\s*>/.test(line)) {
        const quote: string[] = []; while (i < source.length && (/^\s*>/.test(source[i]) || !source[i].trim())) { quote.push(source[i].replace(/^\s*> ?/, "")); i++; }
        blocks.push(<blockquote key={`${prefix}-${i}`}>{renderBlocks(quote, `${prefix}-quote-${i}`)}</blockquote>); continue;
      }
      const list = line.match(/^(\s*)([-+*]|\d+[.)])\s+(.+)/);
      if (list) {
        const ordered = /^\d/.test(list[2]); const items: React.ReactNode[] = [];
        while (i < source.length) {
          const item = source[i].match(/^(\s*)([-+*]|\d+[.)])\s+(.+)/); if (!item || /^\d/.test(item[2]) !== ordered) break;
          const textLines = [item[3]]; i++;
          while (i < source.length && /^\s{2,}\S/.test(source[i]) && !/^(\s*)([-+*]|\d+[.)])\s+/.test(source[i])) textLines.push(source[i].trim()), i++;
          items.push(<li key={`${prefix}-li-${i}`}>{inline(textLines.join("\n"), `${prefix}-li-${i}`)}</li>);
        }
        const List = ordered ? "ol" : "ul"; blocks.push(<List key={`${prefix}-list-${i}`}>{items}</List>); continue;
      }
      const paragraph: string[] = [line]; i++;
      while (i < source.length && source[i].trim() && !/^\s*(#{1,6})\s+/.test(source[i]) && !/^\s*(```|~~~|>|[-+*]\s+|\d+[.)]\s+)/.test(source[i])) paragraph.push(source[i++]);
      blocks.push(<p key={`${prefix}-p-${i}`}>{inline(paragraph.join("\n"), `${prefix}-p-${i}`)}</p>);
    }
    return blocks;
  };
  return <div className="studio-markdown">{renderBlocks(lines)}</div>;
}

type Draft = { text: string; notes: Annotation[]; plate?: {name: string; png: string} };
function compose(text: string, notes: Annotation[]) {
  return [text, ...notes.map(note => note.reference + "\n" + note.text.trim())].filter(Boolean).join("\n");
}

type Context = {
  annotationTarget: React.RefObject<AnnotationTarget | null> | null;
  paths: string[]; openFile: (path: string) => void; currentFile: string | null; locked: boolean;
};
export function CloudChat({ revision, project: defaultProject, rail, toggleRail, select, cycleTheme, showWork, ...context }: Context & {
  revision: number; project: string; rail: boolean; toggleRail: () => void; select: () => void;
  cycleTheme: () => void; showWork: () => void;
}) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [adding, setAdding] = useState(false);
  const [projectName, setProjectName] = useState("");
  const [projectError, setProjectError] = useState("");
  const [switching, setSwitching] = useState(false);
  const [drafts] = useState<Map<string, Draft | string>>(() => {
    try { return new Map(JSON.parse(sessionStorage.getItem(projectKey("sca.drafts")) ?? "[]")); }
    catch { return new Map(); }
  });
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState(false);
  const [pinned, setPinned] = useState<Set<string>>(() => {
    try { return new Set(JSON.parse(localStorage.getItem(projectKey("sca.pins")) ?? "[]")); }
    catch { return new Set(); }
  });
  function pin() {
    const next = new Set(pinned);
    if (next.has(thread)) next.delete(thread); else next.add(thread);
    setPinned(next);
    try { localStorage.setItem(projectKey("sca.pins"), JSON.stringify([...next])); } catch { /* session only */ }
  }
  const [thread, setThread] = useState("");
  const [activity, setActivity] = useState("");
  const [copied, setCopied] = useState("");
  const { t } = useI18n();
  const [history, setHistory] = useState<History>();
  const current = history?.versions.find(v => v.id === history.current);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [direct, setDirect] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [web, setWeb] = useState(false);
  const [creating, setCreating] = useState(false);
  const project = projects.find(row => row.id === projectId)?.name ?? (projectId ? "…" : defaultProject);
  const switchLocked = context.locked || switching || busy;
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/api/projects", { signal: ctrl.signal, cache: "no-store" })
      .then(async response => {
        if (!response.ok) throw new Error();
        setProjects((await response.json()).items);
      }).catch(() => { if (!ctrl.signal.aborted) setProjectError("unavailable"); });
    return () => ctrl.abort();
  }, []);
  async function addProject() {
    if (switchLocked || !projectName.trim()) return;
    setSwitching(true);
    try {
      const response = await fetch("/api/projects", {
        method: "POST", headers: { "Content-Type": "application/json", "X-SCA-Project": "1" },
        body: JSON.stringify({name: projectName.trim()}),
      });
      const result = await response.json();
      if (!response.ok) {
        setProjectError(result.error === "DUPLICATE_NAME" ? "duplicate" : "failed");
        setSwitching(false);
        return;
      }
      switchProject(result.id);
    } catch {
      setProjectError("unavailable");
      setSwitching(false);
    }
  }

  useEffect(() => {
    const ctrl = new AbortController();
    getHistory(ctrl.signal).then(setHistory).catch(() => { if (!ctrl.signal.aborted) setHistory(undefined); });
    return () => ctrl.abort();
  }, [revision]);

  async function list(next?: string, signal?: AbortSignal) {
    setFailure("");
    setBusy(true);
    try {
      const page = await cloud<{ items: Thread[]; next_cursor: string | null; direct?: string }>("threads", { cursor: next }, signal);
      setDirect(page.direct ?? "");
      setThreads(old => next ? [...old, ...page.items] : page.items);
      setCursor(page.next_cursor);
      setReady(true);
      if (!next) {
        let previous = "";
        try { previous = sessionStorage.getItem(projectKey("sca.thread")) ?? ""; } catch { /* unavailable */ }
        setThread(old => old || page.items.find(row => row.id === previous)?.id || page.items[0]?.id || "");
      }
    } catch (e) {
      if (!signal?.aborted) setFailure((e as Error).message);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }

  useEffect(() => {
    const ctrl = new AbortController();
    void list(undefined, ctrl.signal);
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    if (thread) {
      try { sessionStorage.setItem(projectKey("sca.thread"), thread); } catch { /* unavailable */ }
    }
  }, [thread]);

  async function create() {
    setBusy(true);
    setFailure("");
    try {
      const row = await cloud<Thread>("create", { title });
      setThreads(old => [row, ...old]);
      setQuery("");
      setThread(row.id);
      setWeb(false);
      select();
      setTitle("");
      setCreating(false);
    } catch (e) { setFailure((e as Error).message); }
    finally { setBusy(false); }
  }

  const linked = ready && (direct ? threads.some(x => x.id === current?.session) : !current?.session?.startsWith("direct_"))
    ? current?.session : undefined;
  const activeTitle = threads.find(row => row.id === thread)?.title;
  const matches = threads.filter(row => [row.title, row.id, project].some(text => text?.toLowerCase().includes(query.trim().toLowerCase())));
  function threadButton(row: Thread) {
    return <button type="button" key={row.id} aria-current={row.id === thread ? "true" : undefined}
      className="studio-thread" title={row.title || row.id}
      onClick={() => { setWeb(false); setThread(row.id); select(); }}>
      <span className="truncate">{row.title || row.id}</span>
    </button>;
  }
  return <>
    <aside className="studio-rail">
      <div className="studio-brand"><Box /><strong>SimpleCAD</strong>
        <button className="ml-auto" aria-label={t("Collapse navigation")} title={t("Collapse navigation")} onClick={toggleRail}><PanelLeft /></button>
      </div>
      <nav aria-label={t("Conversations")} className="min-h-0 flex-1 overflow-auto">
      <button className="studio-nav" disabled={!ready || busy} aria-expanded={creating}
        onClick={() => { setAdding(false); setCreating(open => !open); }}><SquarePen />{t("New conversation")}</button>
      {creating && <form className="space-y-1" onSubmit={e => { e.preventDefault(); void create(); }}>
        <input autoFocus required className="w-full rounded-md bg-muted px-2 py-1.5" value={title} maxLength={100}
          aria-label={t("Conversation title")} placeholder={t("Conversation title")} onChange={e => setTitle(e.target.value)} />
        <Button size="sm" disabled={busy || !title.trim()}>{t("Create conversation")}</Button>
      </form>}
      <button className="studio-nav" aria-expanded={adding} disabled={switchLocked} onClick={() => {
        setAdding(!adding); setCreating(false); setProjectError("");
      }}><FolderPlus />{t("New project")}</button>
      {adding && <form className="space-y-2 px-2 py-1" onSubmit={event => { event.preventDefault(); void addProject(); }}
        onKeyDown={event => { if (event.key === "Escape") { event.preventDefault(); setAdding(false); } }}>
        <input autoFocus required maxLength={64} className="w-full rounded-lg bg-background px-2 py-1.5"
          aria-label={t("Project name")} placeholder={t("Project name")} value={projectName}
          onChange={event => {setProjectName(event.target.value); setProjectError("");}} />
        <div className="flex gap-1">
          <Button size="sm" disabled={switchLocked || !projectName.trim()}>{t("Create project")}</Button>
          <Button size="sm" variant="ghost" type="button" onClick={() => setAdding(false)}>{t("Cancel")}</Button>
        </div>
      </form>}
      {projectError && <p role="alert" className="px-2 text-xs text-fail">{projectError === "duplicate" ? t("Project name already exists")
        : projectError === "unavailable" ? t("Restart the local editor to enable projects") : t("Could not create project")}</p>}
      <button className="studio-nav" aria-expanded={search} onClick={() => { setQuery(""); setSearch(!search); }}><Search />{t("Search conversations")}</button>
      {search && <input autoFocus type="search" className="w-full rounded-md border bg-background px-2 py-1.5"
        aria-label={t("Search conversations")} placeholder={t("Search conversations")} value={query} onChange={e => setQuery(e.target.value)} />}
      {linked && <button className="studio-nav" onClick={() => { setWeb(false); setThread(linked); select(); }}>{t("Linked conversation")}</button>}
      {matches.some(row => pinned.has(row.id)) && <><div className="studio-label">{t("Pinned")}</div>
        {matches.filter(row => pinned.has(row.id)).map(threadButton)}</>}
      <div className="studio-label">{t("Projects")}<button disabled={busy} onClick={() => void list()} aria-label={t("Reload conversations")} title={t("Reload conversations")}><RefreshCw /></button></div>
      <details open key={query}><summary aria-current="page" title={project}><Folder /><span className="truncate">{project}</span><ChevronDown className="ml-auto" /></summary>
        {matches.filter(row => !pinned.has(row.id)).map(threadButton)}
        {query && !matches.length && <p className="px-3 text-xs">{t("No matching conversations")}</p>}
      </details>
      {cursor && <Button size="sm" disabled={busy} onClick={() => void list(cursor)}>{t("More conversations")}</Button>}
      {[{id: "", name: defaultProject}, ...projects].filter(row => row.id !== projectId &&
        row.name.toLowerCase().includes(query.trim().toLowerCase())).map(row =>
        <button className="studio-nav" key={row.id} disabled={switchLocked} title={row.name}
          onClick={() => switchProject(row.id)}><Folder /><span className="truncate">{row.name}</span></button>)}
      {failure && failure !== "NOT_CONFIGURED" && <p role="alert" className="break-words text-fail">{t("Cloud request failed")} · {failure}</p>}
      </nav>
      <footer><Monitor />{t("Local workspace")}
        {!direct && <button className="ml-auto" onClick={() => {setWeb(!web); select();}}>{web ? t("API chat") : t("Web console")}</button>}
        <button className="ml-auto" aria-label={t("Theme")} title={t("Theme")} onClick={cycleTheme}><Moon /></button>
      </footer>
    </aside>
    <section id="agent-workspace" aria-label={t("Cloud Agent")} data-testid="agent-workspace">
      <header>
        {!rail && <button aria-label={t("Conversations")} title={t("Conversations")} onClick={toggleRail}><PanelLeft /></button>}
        <strong className="min-w-0 flex-1 truncate" title={activeTitle || direct}>{activeTitle || direct || "Agent"}</strong>
        {thread && activity && activity !== "IDLE" && !web && <span className="studio-status">{activity}</span>}
        {thread && !web && <>
          <button aria-label={t("Copy session ID")} title={t("Session ID") + " · " + thread} onClick={async () => {
            try { await navigator.clipboard.writeText(thread); setCopied(thread); window.setTimeout(() => setCopied(""), 1500); }
            catch { window.prompt(t("Session ID"), thread); }
          }}>{copied === thread ? t("Copied") : <Copy />}</button>
          <button onClick={pin} aria-pressed={pinned.has(thread)} title={pinned.has(thread) ? t("Unpin conversation") : t("Pin conversation")} aria-label={pinned.has(thread) ? t("Unpin conversation") : t("Pin conversation")}><Pin /></button>
        </>}
        <button className="studio-mobile" onClick={showWork}><Box />{t("Model preview")}</button>
      </header>
      {web && <iframe title="PhySpaceAI" className="min-h-0 flex-1" referrerPolicy="no-referrer"
        sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads" src="https://test.aiad.physpace.tech/login" />}
      <div className={web ? "hidden" : "flex min-h-0 flex-1 flex-col"}>
      {failure === "NOT_CONFIGURED" ? <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3 text-sm">
        <p>{t("Use the web console to sign in, or restart with your Org URL for chat and version links.")}</p>
        <code className="block break-all bg-muted p-2">sca edit . --physpace https://ORG_HOST</code>
        <p>{t("Enter the Org API key only at the terminal prompt.")}</p>
        <a href="https://test.aiad.physpace.tech/me/keys" target="_blank" rel="noreferrer" className="underline">{t("Manage API keys")}</a>
      </div> : ready && thread ? <Conversation {...context} annotationTarget={web ? null : context.annotationTarget} drafts={drafts} key={thread} thread={thread} history={history} direct={direct} setActivity={setActivity} />
        : <div className="flex flex-1 flex-col items-center justify-center gap-3 text-muted-foreground">
            <p>{t("Choose a conversation")}</p>
            <Button disabled={!ready || busy} onClick={() => { if (!rail) toggleRail(); setCreating(true); }}>{t("New conversation")}</Button>
          </div>}
      </div>
      <footer><Folder /><span className="max-w-[45%] truncate" title={project}>{project}</span><span className="ml-auto" /><GitBranch />
        <span className="truncate" title={current?.id}>{current ? history?.branch + " · " + versionName(current) : t("No local version")}</span>
      </footer>
    </section>
  </>;

}

function Conversation({ annotationTarget, thread, history, direct, setActivity, drafts, paths, currentFile, openFile, locked }: Context & { drafts: Map<string, Draft | string>; thread: string; history?: History; direct: string; setActivity: (value: string) => void }) {
  const { t } = useI18n();
  const [rows, setRows] = useState<Message[]>([]);
  const [savedDraft, updateDraft] = useState<Draft>(() => {
    const value = drafts.get(thread) ?? "";
    return typeof value === "string" ? {text: value, notes: []} : value;
  });
  const { text: draft, notes, plate } = savedDraft;
  const platePicker = useRef<HTMLInputElement>(null);
  const [readingPlate, setReadingPlate] = useState(false);
  const [expanded, setExpanded] = useState(false);
  function setDraft(text: string, next = notes, image: Draft["plate"] | null = plate ?? null) {
    const value = {text, notes: next, plate: image ?? undefined};
    if (text || next.length || image) drafts.set(thread, value); else drafts.delete(thread);
    try { sessionStorage.setItem(projectKey("sca.drafts"), JSON.stringify([...drafts], (key, val) => key === "plate" ? undefined : val)); } catch { /* tab memory only */ }
    updateDraft(value);
    if (!next.length) setExpanded(false);
  }
  function changeNotes(next: Annotation[]) {
    pending.current = "";
    setDraft(draft, next);
  }
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [catalog, setCatalog] = useState<Catalog>();
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("");
  const [catalogFailed, setCatalogFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const selected = catalog?.models.find(m => m.id === model);
  const defaultName = catalog?.models.find(m => m.id === catalog.default)?.name;
  useEffect(() => {
    if (direct) return;
    const ctrl = new AbortController();
    setCatalogFailed(false);
    loadCatalog(ctrl.signal).then(data => {
      if (!ctrl.signal.aborted) setCatalog(data);
    }).catch(() => { if (!ctrl.signal.aborted) setCatalogFailed(true); });
    return () => ctrl.abort();
  }, [direct, retry]);
  const pending = useRef("");
  const bottom = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const stream = useRef<AbortController | null>(null);
  const [live, setLive] = useState<Message[]>([]);
  const [streaming, setStreaming] = useState(false);
  const retryMessage = useRef("");
  const errors: Record<string, string> = {
    TLS_CERTIFICATE_ERROR: t("Cannot verify the model server certificate. Check network sign-in or switch networks."),
    TLS_CONNECTION_ERROR: t("Could not establish a secure connection to the model server."),
    DNS_ERROR: t("Cannot resolve the model server address. Check your network."),
    CONNECTION_TIMEOUT: t("The model server timed out."),
    AGENT_STEP_LIMIT: t("The Agent reached the step limit. Review its changes before continuing."),
    CONNECTION_FAILED: t("Cannot connect to the model server. Check your network."),
    CONNECTION_OR_RESPONSE_ERROR: t("Model request failed. Check network sign-in and the provider endpoint."),
    INVALID_RESPONSE: t("The model returned an unreadable response."),
    INCOMPLETE_RESPONSE: t("The response ended early. Your draft was restored."),
    "HTTP 401": t("The provider rejected the API key."),
    "HTTP 402": t("Insufficient provider balance."),
    "HTTP 429": t("Too many requests. Try again later."),
  };
  const waitingUntil = useRef(0);
  useEffect(() => () => stream.current?.abort(), []);
  const current = history?.versions.find(v => v.id === history.current);
  const question = rows.flatMap(m => m.parts).find(p => p.state === "waiting_user");
  const outgoing = question ? draft : compose(draft, notes);
  const tooLong = outgoing.length > (question ? 4000 : 16000);
  const canSend = !readingPlate && (!plate || !!direct) && !!outgoing.trim() && !tooLong && (question || notes.every(note => note.text.trim()));
  const composer = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(annotationTarget, () => ({
    thread,
    append(note) {
      if (busy || question) return t("Wait for the current Agent request to finish.");
      const text = compose(draft, [...notes, note]);
      if (text.length > 16000) return t("Shorten the draft before adding this annotation.");
      changeNotes([...notes, note]);
      requestAnimationFrame(() => {
        const input = composer.current;
        if (input) {
          input.focus();
          input.setSelectionRange(draft.length, draft.length);
          input.scrollTop = input.scrollHeight;
        }
      });
      return "";
    },
  }));
  const running = rows.some(m => m.status === "streaming" || m.status === "queued");

  useEffect(() => {
    const ctrl = new AbortController();
    if (streaming) return;
    let timer: number;
    let previous: Message[] = [];
    async function poll() {
      try {
        previous = await readMessages(thread, previous, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setRows(previous);
        const active = previous.some(m => m.status === "streaming" || m.status === "queued");
        setActivity(active ? "RUNNING" : previous.at(-1)?.status === "failed" ? "ERROR" : "IDLE");
        if (active || previous.at(-1)?.role === "assistant" && previous.at(-1)?.status === "failed") waitingUntil.current = 0;
        timer = window.setTimeout(poll, active || Date.now() < waitingUntil.current ? 450 : 12000);
      } catch (e) {
        if (!ctrl.signal.aborted) { setFailure((e as Error).message); setActivity("ERROR"); }
      }
    }
    setActivity("");
    void poll();
    return () => { ctrl.abort(); window.clearTimeout(timer); };
  }, [thread, refresh, setActivity, streaming]);
  useEffect(() => {
    const panel = bottom.current?.parentElement;
    if (follow.current && panel) panel.scrollTop = panel.scrollHeight;
  }, [rows, live]);

  async function sendDirect() {
    const ctrl = new AbortController();
    stream.current = ctrl;
    const id = pending.current;
    const user: Message = {id, seq: rows.length + 1, role: "user", status: "completed",
      parts: [{id, type: "text", state: "completed", content: {text: outgoing}}]};
    let text = "", reasoning = "", model = direct;
    const toolEvents: {id: string; type: string; state: string; content: {name: string; text?: string}}[] = [];
    function render(status: string) {
      const parts: Message["parts"] = [{id: "answer", type: "text", state: status, content: {text}}];
      if (reasoning) parts.push({id: "reasoning", type: "reasoning", state: status, content: {text: reasoning}});
      parts.push(...toolEvents);
      setLive([user, {id: id + "-reply", seq: user.seq + 1, role: "assistant", model_name: model, status, parts}]);
    }
    setStreaming(true);
    setActivity("RUNNING");
    render("queued");
    updateDraft({text: "", notes: []});
    try {
      const saved = await streamReply({thread, text: outgoing, client_message_id: id, agent_mode: true, plate_png: plate?.png}, ctrl.signal, chunk => {
        if (chunk.tool) {
          const event = JSON.parse(chunk.tool);
          const last = toolEvents.at(-1);
          if (last && last.content.name === event.name && last.state === "running") {last.state = event.state; last.content = event;}
          else toolEvents.push({id: "tool-" + toolEvents.length, type: "tool", state: event.state, content: event});
        }
        text += chunk.text ?? "";
        reasoning += chunk.reasoning ?? "";
        model = chunk.model ?? model;
        render(text || reasoning ? "streaming" : "queued");
      });
      if (saved) setRows(old => [...old.filter(row => !saved.some(item => item.id === row.id)), ...saved]);
      setLive([]);
      setDraft("", [], null);
      pending.current = "";
    } catch (error) {
      render(ctrl.signal.aborted ? "stopped" : "failed");
      updateDraft(savedDraft);
      if (!ctrl.signal.aborted) {
        retryMessage.current = id;
        throw error;
      }
    } finally {
      stream.current = null;
      setStreaming(false);
    }
  }

  async function act(action: "send" | "answer" | "cancel" | "link", message?: Message) {
    setFailure("");
    retryMessage.current = "";
    setBusy(true);
    try {
      if (action === "link" && history && message) {
        await historyCommand(history, "history/annotate", {
          id: history.current, session: thread, message: message.id,
        });
      } else {
        if (action === "send") {
          follow.current = true;
          pending.current ||= crypto.randomUUID();
          if (direct) return await sendDirect();
        }
        await cloud(action, action === "cancel" ? {thread} : action === "answer"
          ? {thread, text: draft, part_id: question?.id}
          : {thread, text: outgoing, client_message_id: pending.current, ...modelFields(selected, effort)});
        if (action !== "cancel" && drafts.get(thread) === savedDraft) { setDraft("", action === "answer" ? notes : []); pending.current = ""; }
        if (action !== "cancel") waitingUntil.current = Date.now() + 15000;
        setRefresh(r => r + 1);
      }
    } catch (e) { setFailure((e as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="studio-messages" onScroll={event => {
      const el = event.currentTarget;
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 64;
    }}>
      {[...rows, ...live].map(m => <article key={m.id} data-role={m.role}>
        {m.role !== "user" && <div className="flex items-center justify-between text-xs">
          <strong>Agent</strong>
          {m.status !== "completed" && <span role="status">{
            m.status === "queued" ? t("Waiting for response…") : m.status === "streaming" ?
              (messageText(m) ? t("Responding…") : m.parts.some(p => p.type === "tool") ? t("Executing…") : t("Thinking…")) :
              m.status === "stopped" ? t("Stopped") : m.status === "failed" ? t("Response interrupted") : m.status
          }</span>}
        </div>}
        {m.role === "assistant" && (() => {
          const process = m.parts.filter(part => part.type === "tool" || ["reasoning", "thinking", "reasoning_summary"].includes(part.type));
          if (!process.length) return null;
          const active = m.status === "streaming" || m.status === "queued";
          const label = active ? (process.some(part => part.type === "tool") ? t("Executing…") : t("Thinking…")) : t("Thinking process");
          return <details className="studio-process studio-process-group" key="agent-process">
            <summary>{label}</summary>
            <div className="studio-process-items">{process.map((part, index) => {
              const tool = part.type === "tool";
              return <details key={part.id ?? index}>
                <summary>{tool ? part.content.name || t("Agent tool") : t("Thinking process")}
                  {tool && <span className="ml-2">{part.state === "completed" ? t("Completed") :
                    part.state === "running" ? t("Executing…") : part.state === "failed" ? t("Failed") : part.state}</span>}</summary>
                <MarkdownText text={part.content.text || (tool ? part.content.input?.question ?? "" : "")} />
              </details>;
            })}</div>
          </details>;
        })()}
        <MarkdownText text={messageText(m)} />
        {m.role === "assistant" && paths.filter(path => messageText(m).includes(path)).map(path =>
          <button key={path} className="studio-file-link" disabled={locked} onClick={() => openFile(path)}>
            <FileCode /><span className="truncate">{path}</span>
          </button>)}
        {current && !live.includes(m) && <Button className="studio-link" size="sm" variant="ghost" disabled={busy || current.message === m.id}
          onClick={() => void act("link", m)}>{current.message === m.id ? t("Linked to this version") : current.session ? t("Replace version link") : t("Link to current version")}</Button>}
      </article>)}
      <div ref={bottom}/>
    </div>
    <div className="studio-compose">
      {failure && <div className="text-fail" role="alert">
        {errors[failure] ?? (t("Cloud request failed") + " · " + failure)}
        {retryMessage.current && retryMessage.current === pending.current && canSend
          ? <button disabled={busy} className="ml-1 underline" onClick={() => void act("send")}>{t("Resend message")}</button>
          : <button className="ml-1 underline" onClick={() => { setFailure(""); setRefresh(r => r+1); }}>{t("Dismiss")}</button>}
      </div>}
      {!direct && <p>{t("Only your message goes to the cloud. Agent runs can use credits.")}</p>}
      {plate && <div className="studio-notes">
        <div className="studio-note-chip">
          <span className="min-w-0 truncate" title={plate.name}>{plate.name}</span>
          <button type="button" disabled={busy} aria-label={t("Remove drawing")}
            onClick={() => { pending.current = ""; setDraft(draft, notes, null); }}><X /></button>
        </div>
        <div className="text-xs text-muted-foreground">{t("Holes measured locally. Only dimensions are sent.")}</div>
      </div>}
      {!!notes.length && !question && <div className="studio-notes">
        <div className="studio-note-chip">
          <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <MessageSquareText />{t("{{amount}} comments", {amount: notes.length})}
          </button>
          <button type="button" disabled={busy} aria-label={t("Remove all comments")} title={t("Remove all comments")}
            onClick={() => changeNotes([])}><X /></button>
        </div>
        {expanded && notes.map((note, index) => <div className="studio-note-item" key={index}>
          <div className="flex items-center justify-between gap-2">
            <span className="truncate" title={note.reference}>{note.label}</span>
            <button type="button" disabled={busy} aria-label={t("Remove comment")} onClick={() => changeNotes(notes.filter((_, i) => i !== index))}><X /></button>
          </div>
          <textarea aria-label={note.label} disabled={busy} rows={1} maxLength={2000} value={note.text}
            onChange={e => changeNotes(notes.map((item, i) => i === index ? {...item, text: e.target.value} : item))} />
        </div>)}
      </div>}
      {tooLong && <div className="text-fail" role="alert">{t("Message too long. Shorten your text or comments.")}</div>}
      <textarea ref={composer} disabled={busy} className="w-full resize-none p-1 text-sm" onKeyDown={e => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (canSend && !busy && (!running || question)) void act(question ? "answer" : "send");
          }
        }} aria-label={t("Message the Agent")} rows={2} maxLength={question ? 4000 : 16000}
        value={draft} placeholder={question ? t("Answer the Agent") : t("Describe your model. Enter to send, Shift+Enter for a new line.")}
        onChange={e => { pending.current = ""; setDraft(e.target.value); }}/>
      <div className="flex items-center gap-1">
      <button aria-label={t("Insert file name")} title={t("Insert file name")} disabled={busy || !currentFile}
        onClick={() => { pending.current = ""; setDraft((draft + "@" + currentFile + " ").slice(0, question ? 4000 : 16000)); }}><Plus /></button>
      {direct && !question && <>
        <input type="file" hidden ref={platePicker} accept="image/png" onChange={async e => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (!file) return;
          if (file.type !== "image/png" || file.size > 1048576) {
            setFailure(t("Use a PNG of at most 1 MiB.")); return;
          }
          setReadingPlate(true);
          try {
            const reader = new FileReader();
            const url = await new Promise<string>((resolve, reject) => {
              reader.onload = () => resolve(String(reader.result));
              reader.onerror = reject;
              reader.readAsDataURL(file);
            });
            setFailure("");
            pending.current = "";
            const prior = drafts.get(thread);
            if (!prior || prior === savedDraft || typeof prior === "string") {
              setDraft(draft, notes, {name: file.name, png: url.split(",")[1]});
            } else {
              setDraft(prior.text, prior.notes, {name: file.name, png: url.split(",")[1]});
            }
            composer.current?.focus();
          } catch { setFailure(t("Could not read drawing.")); }
          finally { setReadingPlate(false); }
        }}/>
        <button type="button" disabled={busy || readingPlate} aria-label={t("Attach hole layout")}
          title={t("Attach a cropped plate top view with solid black holes on white (PNG)")}
          onClick={() => platePicker.current?.click()}><ImagePlus /></button>
      </>}
      {direct && <span className="min-w-0 flex-1 truncate px-2 py-1 text-right text-muted-foreground" title={direct}>{direct}</span>}
      {!direct && !question && <>
        {catalogFailed && <button className="underline" onClick={() => setRetry(r => r + 1)}>{t("Model list unavailable. Using platform default. Retry")}</button>}
        {catalog && catalog.models.length === 0 && <p>{t("Platform default")}</p>}
        {catalog && catalog.models.length > 0 && <div className="flex min-w-0 flex-1 gap-1">
          <select className="min-w-0 flex-1 rounded-md bg-background px-1.5 py-1" aria-label={t("Agent model")} disabled={busy} value={model}
            onChange={e => { pending.current = ""; setModel(e.target.value); setEffort(""); }}>
            <option value="">{t("Platform default")}{defaultName && ` · ${defaultName}`}</option>
            {catalog.models.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
          {!!selected?.efforts.length && <select className="max-w-1/2 rounded-md bg-background px-1.5 py-1" aria-label={t("Reasoning effort")} disabled={busy} value={effort}
            onChange={e => { pending.current = ""; setEffort(e.target.value); }}>
            <option value="">{t("Model default")}{selected.default_effort && ` · ${selected.default_effort}`}</option>
            {selected.efforts.map(e => <option key={e} value={e}>{e}</option>)}
          </select>}
        </div>}
      </>}
      {busy && !streaming && <p aria-live="polite">{t("Processing…")}</p>}
      <div className="ml-auto flex justify-end gap-1">
        {streaming && <Button variant="ghost" size="sm" onClick={() => stream.current?.abort()}>{t("Stop run")}</Button>}
        {running && !direct && <Button variant="outline" size="sm" disabled={busy} onClick={() => void act("cancel")}>{t("Stop run")}</Button>}
        <Button className="studio-send" size="sm" aria-label={question ? t("Reply to Agent") : t("Send message")} disabled={busy || (running && !question) || !canSend} onClick={() => void act(question ? "answer" : "send")}><ArrowUp /></Button>
      </div>
      </div>
    </div>
  </>;
}
