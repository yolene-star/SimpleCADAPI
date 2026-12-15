import { useLayoutEffect, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { Check, MessageSquarePlus, SlidersHorizontal, X } from "lucide-react";
import { useI18n } from "@/i18n";
import type { PickResult, SceneView } from "@/scene/scene-view";
import { Button } from "./ui/button";

export type Annotation = { label: string; reference: string; text: string };
export type AnnotationTarget = { thread: string; append: (note: Annotation) => string };
type Anchor = Pick<PickResult, "nodeId" | "entityId" | "mode"> & { name: string; x: number; y: number };

export function useModelAnnotation(view: RefObject<SceneView | null>, file: string | null, version: number,
  mode: PickResult["mode"], kind: string, disabled: boolean) {
  const { t } = useI18n();
  const [details, setDetails] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const target = useRef<AnnotationTarget | null>(null);
  const [thread, setThread] = useState("");
  const [anchor, setAnchor] = useState<Anchor>();
  const [draft, setDraft] = useState("");
  const [message, setMessage] = useState("");
  const active = !!thread && !disabled;
  function cancel() {
    setDetails(false);
    setDraft("");
    setThread("");
    setAnchor(undefined);
    setMessage("");
  }
  useEffect(() => {
    setAnchor(undefined);
    setMessage("");
  }, [mode]);
  useEffect(cancel, [file, version, disabled]);
  useEffect(() => {
    if (!message || active) return;
    const timer = setTimeout(() => setMessage(""), 3200);
    return () => clearTimeout(timer);
  }, [message, active]);
  useEffect(() => {
    if (!active) return;
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.isComposing) {
        event.preventDefault();
        event.stopPropagation();
        cancel();
      }
    }
    window.addEventListener("keydown", escape, true);
    return () => window.removeEventListener("keydown", escape, true);
  }, [active]);

  function pick(hit: PickResult) {
    const scene = view.current;
    if (!scene || !hit.pointer || hit.mode !== mode) return;
    if (mode !== "component" && !hit.entityId) return miss();
    setMessage("");
    const node = scene.nodes.find(n => n.node_id === hit.nodeId);
    const rect = scene.engine.domElement.getBoundingClientRect();
    setAnchor({nodeId: hit.nodeId, entityId: hit.entityId, mode, name: node?.display_name || node?.definition_id || hit.nodeId,
      x: (hit.pointer.x - rect.left) / rect.width, y: (hit.pointer.y - rect.top) / rect.height});
  }
  function miss() {
    if (!anchor) setMessage(t("No {{kind}} selected. Try again.", { kind }));
  }
  const label = t("Annotate selection");
  const button = <Button variant="ghost" size="sm" data-testid="annotate" title={label} aria-label={label}
    aria-pressed={active} disabled={disabled || !file} onClick={() => {
      if (active) return cancel();
      if (document.querySelector("#live-inspection [data-effects=true]")) return setMessage(t("Reset inspection effects before annotating."));
      if (!target.current) return setMessage(t("Open an Agent conversation first."));
      setMessage("");
      setThread(target.current.thread);
    }}><MessageSquarePlus /><span className="hidden @[510px]:inline">{t("Annotate")}</span></Button>;

  useLayoutEffect(() => {
    const box = form.current;
    const area = box?.parentElement;
    if (!box || !area || !anchor) return;
    function place() {
      if (!box || !area || !anchor) return;
      const w = area.clientWidth, h = area.clientHeight;
      const x = anchor.x * w, y = anchor.y * h;
      const left = x > w / 2;
      const space = (left ? x : w - x) - 20;
      const below = space < 232;
      box.style.width = Math.min(332, below ? w - 16 : space) + "px";
      const dx = below ? x - box.offsetWidth / 2 : left ? x - box.offsetWidth - 11 : x + 11;
      const dy = below ? y + 16 : y - 24;
      box.style.left = Math.max(8, Math.min(w - box.offsetWidth - 8, dx)) + "px";
      box.style.top = Math.max(8, Math.min(h - box.offsetHeight - 8, dy)) + "px";
    }
    const observer = new ResizeObserver(place);
    observer.observe(area);
    observer.observe(box);
    place();
    return () => observer.disconnect();
  }, [anchor]);
  const popup = active && anchor && anchor.mode === mode ? <div className="pointer-events-none absolute inset-0 z-30" onPointerDown={e => e.stopPropagation()}>
    <span className="studio-note-pin" style={{left: anchor.x * 100 + "%", top: anchor.y * 100 + "%"}} />
    <form ref={form} className="pointer-events-auto studio-annotation" role="dialog" aria-label={label}
      onSubmit={event => {
        event.preventDefault();
        const text = String(new FormData(event.currentTarget).get("note") ?? "").trim();
        if (!text) return;
        if (!target.current || target.current.thread !== thread) return setMessage(t("Return to the original conversation to add this annotation."));
        const reference = `@${file} · ${anchor.name} · ${kind} [${anchor.nodeId}]${anchor.entityId ? ` [${anchor.entityId}]` : ""}`;
        const error = target.current.append({ label: kind + " · " + anchor.name, reference, text });
        if (error) return setMessage(error);
        cancel();
        setMessage(t("Annotation added to the Agent draft."));
      }}>
      <div className="studio-note-row">
        <button type="button" title={kind + " · " + anchor.name} aria-label={t("Annotation target")} aria-expanded={details}
          onClick={() => setDetails(!details)}><SlidersHorizontal /></button>
        <textarea autoFocus name="note" value={draft} onChange={e => setDraft(e.target.value)} rows={1} maxLength={2000} required aria-label={t("Selection annotation")}
          placeholder={t("Add a comment…")} onKeyDown={e => {
          e.stopPropagation();
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }
        }} />
        <button type="button" aria-label={t("Cancel")} title={t("Cancel")} onClick={cancel}><X /></button>
        <button type="submit" disabled={!draft.trim()} aria-label={t("Add to conversation")} title={t("Add to conversation")}><Check /></button>
      </div>
      {details && <p>{kind} · {anchor.name}<br/>{anchor.entityId || anchor.nodeId}</p>}
      {message && <p role="alert" className="text-fail">{message}</p>}
    </form>
  </div> : (active || message) && <div role="status" className="studio-annotation-hint studio-float">
    {message || t("Select a {{kind}} to annotate. Esc to cancel.", { kind })}
  </div>;
  const highlights = useMemo(() => active ? (anchor ? [anchor] : []) : undefined, [active, anchor]);
  return { target, button, popup, active, pick, miss, highlights };
}
