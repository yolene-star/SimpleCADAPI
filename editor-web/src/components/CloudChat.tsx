import { useEffect, useRef, useState } from "react";
import { ArrowUp, Box, Folder, Moon, PanelLeft, Plus, RefreshCw } from "lucide-react";
import { useI18n } from "@/i18n";
import { Button } from "@/components/ui/button";
import { getHistory, historyCommand, versionName, type History } from "@/lib/history";
import { loadCatalog, modelFields, type Catalog, cloud, messageText, readMessages, type Message, type Thread } from "@/lib/physpace";

export function CloudChat({ revision, project, collapse, select, cycleTheme }: {
  revision: number; project: string; collapse: () => void; select: () => void; cycleTheme: () => void;
}) {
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
      if (!next) setThread(old => old || page.items[0]?.id || "");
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

  async function create() {
    setBusy(true);
    setFailure("");
    try {
      const row = await cloud<Thread>("create", { title });
      setThreads(old => [row, ...old]);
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
  return <>
    <aside className="studio-rail">
      <div className="studio-brand"><Box />PhySpaceAI<button className="ml-auto" title={t("Conversations")} onClick={collapse}><PanelLeft /></button></div>
      <nav aria-label={t("Conversations")} className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
      <div className="flex items-center gap-2"><Folder />{project}
        <button className="ml-auto" disabled={busy} onClick={() => void list()} title={t("Reload conversations")}><RefreshCw /></button>
      </div>
      <div className="flex items-center gap-1">
        <Button variant="outline" size="sm" className="min-w-0 flex-1" disabled={!ready || busy}
          aria-expanded={creating} onClick={() => setCreating(open => !open)}><Plus />{t("New conversation")}</Button>
      </div>
      {creating && <form className="space-y-1" onSubmit={e => { e.preventDefault(); void create(); }}>
        <input autoFocus required className="w-full border bg-background p-1" value={title} maxLength={100}
          aria-label={t("Conversation title")} placeholder={t("Conversation title")} onChange={e => setTitle(e.target.value)} />
        <Button size="sm" disabled={busy || !title.trim()}>{t("Create conversation")}</Button>
      </form>}
      {linked && <Button variant="outline" size="sm" className="max-w-full" onClick={() => { setWeb(false); setThread(linked); select(); }}>{t("Linked conversation")}</Button>}
      <ul>{threads.map(row => <li key={row.id}>
        <button type="button" aria-current={row.id === thread ? "true" : undefined}
          className="studio-thread"
          title={row.title || row.id} onClick={() => { setWeb(false); setThread(row.id); select(); }}>{row.title || row.id}</button>
      </li>)}</ul>
      {cursor && <Button size="sm" disabled={busy} onClick={() => void list(cursor)}>{t("More conversations")}</Button>}
      {failure && failure !== "NOT_CONFIGURED" && <p role="alert" className="break-words text-fail">{t("Cloud request failed")} · {failure}</p>}
      </nav>
      <footer>
        <div className="truncate" title={current ? versionName(current) : undefined}>{current ? history?.branch + " · " + versionName(current) : t("No local version")}</div>
        <div className="flex items-center gap-2"><span className="truncate">{direct || "PhySpaceAI"}</span>
          {!direct && <button onClick={() => setWeb(!web)}>{web ? t("API chat") : t("Web console")}</button>}
          <button className="ml-auto" title={t("Theme")} onClick={cycleTheme}><Moon /></button>
        </div>
      </footer>
    </aside>
    <section id="agent-workspace" aria-label={t("Cloud Agent")} data-testid="agent-workspace">
      <header>
        <strong className="min-w-0 flex-1 truncate" title={activeTitle || direct}>{activeTitle || direct || "Agent"}</strong>
        {thread && activity && !web && <span className="studio-status" data-state={activity}>{activity}</span>}
        {thread && <><small className="truncate" title={thread}>{t("Session ID")} {thread}</small>
          <button onClick={async () => {
            try { await navigator.clipboard.writeText(thread); setCopied(thread); window.setTimeout(() => setCopied(""), 1500); }
            catch { window.prompt(t("Session ID"), thread); }
          }}>{copied === thread ? t("Copied") : t("Copy")}</button></>}
      </header>
      {web && <iframe title="PhySpaceAI" className="min-h-0 flex-1" referrerPolicy="no-referrer"
        sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads" src="https://test.aiad.physpace.tech/login" />}
      <div className={web ? "hidden" : "flex min-h-0 flex-1 flex-col"}>
      {failure === "NOT_CONFIGURED" ? <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3 text-sm">
        <p>{t("Use the web console to sign in, or restart with your Org URL for chat and version links.")}</p>
        <code className="block break-all bg-muted p-2">sca edit . --physpace https://ORG_HOST</code>
        <p>{t("Enter the Org API key only at the terminal prompt.")}</p>
        <a href="https://test.aiad.physpace.tech/me/keys" target="_blank" rel="noreferrer" className="underline">{t("Manage API keys")}</a>
      </div> : ready && thread ? <Conversation key={thread} thread={thread} history={history} direct={direct} setActivity={setActivity} />
        : <p className="p-3 text-sm text-muted-foreground">{t("Choose a conversation")}</p>}
      </div>
    </section>
  </>;

}

function Conversation({ thread, history, direct, setActivity }: { thread: string; history?: History; direct: string; setActivity: (value: string) => void }) {
  const { t } = useI18n();
  const [rows, setRows] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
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
  const current = history?.versions.find(v => v.id === history.current);
  const question = rows.flatMap(m => m.parts).find(p => p.state === "waiting_user");
  const running = rows.some(m => m.status === "streaming" || m.status === "queued");

  useEffect(() => {
    const ctrl = new AbortController();
    let timer: number;
    let previous: Message[] = [];
    async function poll() {
      try {
        previous = await readMessages(thread, previous, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setRows(previous);
        const active = previous.some(m => m.status === "streaming" || m.status === "queued");
        setActivity(active ? "RUNNING" : previous.at(-1)?.status === "failed" ? "ERROR" : "IDLE");
        timer = window.setTimeout(poll, active ? 1800 : 12000);
      } catch (e) {
        if (!ctrl.signal.aborted) { setFailure((e as Error).message); setActivity("ERROR"); }
      }
    }
    setActivity("");
    void poll();
    return () => { ctrl.abort(); window.clearTimeout(timer); };
  }, [thread, refresh, setActivity]);
  useEffect(() => { bottom.current?.parentElement?.scrollTo(0, bottom.current.parentElement.scrollHeight); }, [rows.length]);

  async function act(action: "send" | "answer" | "cancel" | "link", message?: Message) {
    setFailure("");
    setBusy(true);
    try {
      if (action === "link" && history && message) {
        await historyCommand(history, "history/annotate", {
          id: history.current, session: thread, message: message.id,
        });
      } else {
        if (action === "send") pending.current ||= crypto.randomUUID();
        await cloud(action, action === "cancel" ? {thread} : action === "answer"
          ? {thread, text: draft, part_id: question?.id}
          : {thread, text: draft, client_message_id: pending.current, ...modelFields(selected, effort)});
        if (action !== "cancel") { setDraft(""); pending.current = ""; }
        setRefresh(r => r + 1);
      }
    } catch (e) { setFailure((e as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="studio-messages">
      {rows.map(m => <article key={m.id} data-role={m.role}>
        <div className="flex items-center justify-between text-xs">
          <strong>{m.role === "user" ? "YOU" : [m.model_name || (direct ? t("Model not reported") : t("Other model")), m.effort].filter(Boolean).join(" · ")}</strong>{m.status !== "completed" && <span>{m.status}</span>}
        </div>
        <p className="whitespace-pre-wrap break-words">{messageText(m)}</p>
        {m.parts.filter(p => p.type === "tool" && p.content.name).map(p => <details key={p.id}><summary>{p.content.name}</summary>{p.state}</details>)}
        {current && <Button className="studio-link" size="sm" variant="ghost" disabled={busy || current.message === m.id}
          onClick={() => void act("link", m)}>{current.message === m.id ? t("Linked to this version") : current.session ? t("Replace version link") : t("Link to current version")}</Button>}
      </article>)}
      <div ref={bottom}/>
    </div>
    <div className="studio-compose">
      {failure && <button className="text-fail" onClick={() => { setFailure(""); setRefresh(r => r+1); }}>{t("Cloud request failed")} · {failure} ↻</button>}
      <p>{direct ? t("Sends this conversation to the provider. No file access. Charges may apply.") : t("Only your message goes to the cloud. Agent runs can use credits.")}</p>
      <textarea disabled={busy} className="w-full resize-none p-1 text-sm" onKeyDown={e => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (draft.trim() && !busy && (!running || question)) void act(question ? "answer" : "send");
          }
        }} aria-label={t("Message the Agent")} rows={2} maxLength={question ? 4000 : 16000}
        value={draft} placeholder={question ? t("Answer the Agent") : t("Describe your model. Enter to send, Shift+Enter for a new line.")}
        onChange={e => { pending.current = ""; setDraft(e.target.value); }}/>
      <div className="flex items-center gap-1">
      {direct && <span className="min-w-0 flex-1 truncate border px-2 py-1" title={direct}>{direct}</span>}
      {!direct && !question && <>
        {catalogFailed && <button className="underline" onClick={() => setRetry(r => r + 1)}>{t("Model list unavailable. Using platform default. Retry")}</button>}
        {catalog && catalog.models.length === 0 && <p>{t("Platform default")}</p>}
        {catalog && catalog.models.length > 0 && <div className="flex min-w-0 flex-1 gap-1">
          <select className="min-w-0 flex-1 border bg-background p-1" aria-label={t("Agent model")} disabled={busy} value={model}
            onChange={e => { pending.current = ""; setModel(e.target.value); setEffort(""); }}>
            <option value="">{t("Platform default")}{defaultName && ` · ${defaultName}`}</option>
            {catalog.models.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
          {!!selected?.efforts.length && <select className="max-w-1/2 border bg-background p-1" aria-label={t("Reasoning effort")} disabled={busy} value={effort}
            onChange={e => { pending.current = ""; setEffort(e.target.value); }}>
            <option value="">{t("Model default")}{selected.default_effort && ` · ${selected.default_effort}`}</option>
            {selected.efforts.map(e => <option key={e} value={e}>{e}</option>)}
          </select>}
        </div>}
      </>}
      {busy && <p aria-live="polite">{t("Processing…")}</p>}
      <div className="ml-auto flex justify-end gap-1">
        {running && <Button variant="outline" size="sm" disabled={busy} onClick={() => void act("cancel")}>{t("Stop run")}</Button>}
        <Button size="sm" aria-label={question ? t("Reply to Agent") : t("Send message")} disabled={busy || (running && !question) || !draft.trim()} onClick={() => void act(question ? "answer" : "send")}><ArrowUp /></Button>
      </div>
      </div>
    </div>
  </>;
}
