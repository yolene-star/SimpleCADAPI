import { useState, type RefObject } from "react";
import { Grid3X3, Layers, Minus, Plus, Scan } from "lucide-react";
import { useI18n } from "@/i18n";
import type { SceneView } from "@/scene/scene-view";

export function ModelControls({ view, onExplode, enabled, exploded = false, controls }: {
  exploded?: boolean;
  controls?: { fit: () => void; zoomBy: (factor: number) => void };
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
      {!controls && <button title={t("Ground grid")} aria-label={t("Ground grid")} aria-pressed={grid}
        onClick={() => { view.current?.engine.setGroundVisible(!grid); setGrid(!grid); }}><Grid3X3 /></button>}
      <button data-testid="explode-toggle" aria-pressed={exploded} disabled={!enabled} onClick={onExplode}><Layers />{exploded ? t("Reassemble") : t("Exploded view")}</button>
    </div>
  );
}
