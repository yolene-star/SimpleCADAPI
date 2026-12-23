import { useEffect, useRef, useSyncExternalStore, useState, type RefObject } from "react";
import { Box, Check, Grid3X3, Layers, Minus, Plus, Scan } from "lucide-react";
import { useI18n } from "@/i18n";
import type { SceneView } from "@/scene/scene-view";

import { displayStyles, getDisplayStyle, setDisplayStyle, subscribeDisplayStyle, type DisplayStyle } from "@/scene/display-style";

export function StylePicker({below = false}: {below?: boolean}) {
  const { t } = useI18n();
  const style = useSyncExternalStore(subscribeDisplayStyle, getDisplayStyle);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  return <div ref={root} className="studio-style-picker" onBlur={e => {
    if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
  }} onKeyDown={e => {
    if (open && e.key === "Escape") {e.stopPropagation(); setOpen(false); trigger.current?.focus();}
  }}>
    <button ref={trigger} title={t("Display style")} aria-label={t("Display style")} aria-expanded={open}
      onClick={() => setOpen(!open)}><Box size={17}/></button>
    {open && <div className="studio-style-options studio-float" data-below={below} role="group" aria-label={t("Display style")}>
      {(Object.keys(displayStyles) as DisplayStyle[]).map(id =>
        <button key={id} aria-pressed={style === id} onClick={() => {
          setDisplayStyle(id); setOpen(false); trigger.current?.focus();
        }}>{t(displayStyles[id].label)}{style === id && <Check size={15}/>}</button>)}
    </div>}
  </div>;
}

export function ModelControls({ view, onExplode, enabled, exploded = false, controls }: {
  exploded?: boolean;
  controls?: { grid: (visible: boolean) => void; fit: () => void; zoomBy: (factor: number) => void };
  view: RefObject<SceneView | null>; onExplode: () => void; enabled: boolean;
}) {
  const { t } = useI18n();
  const [grid, setGrid] = useState(() => view.current?.engine.groundVisible ?? true);
  const zoom = (factor: number) => controls ? controls.zoomBy(factor) : view.current?.engine.zoomBy(factor);
  return (
    <div className="studio-model-controls studio-float">
      <button title={t("Fit view")} aria-label={t("Fit view")} onClick={controls ? controls.fit : () => view.current?.frame()}><Scan /></button>
      <button title={t("Zoom out")} aria-label={t("Zoom out")} onClick={() => zoom(1/1.2)}><Minus /></button>
      <button title={t("Zoom in")} aria-label={t("Zoom in")} onClick={() => zoom(1.2)}><Plus /></button>
      <button title={t("Ground grid")} aria-label={t("Ground grid")} aria-pressed={grid}
        onClick={() => { view.current?.engine.setGroundVisible(!grid); controls?.grid(!grid); setGrid(!grid); }}><Grid3X3 /></button>
      <StylePicker/>
      <button data-testid="explode-toggle" aria-pressed={exploded} disabled={!enabled} onClick={onExplode}><Layers />{exploded ? t("Reassemble") : t("Exploded view")}</button>
    </div>
  );
}
