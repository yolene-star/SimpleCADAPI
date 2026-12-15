import { useState, type ReactNode } from "react";
import { X, ScanSearch } from "lucide-react";

import { cn } from "@/lib/utils";
import { t } from "@/i18n";

/** Whether a card is open, remembered in this browser. */
function useRemembered(key: string): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem(key) === "open";
    } catch {
      return false;
    }
  });
  return [
    open,
    (next) => {
      setOpen(next);
      try {
        window.localStorage.setItem(key, next ? "open" : "closed");
      } catch {
        // storage blocked: the choice lasts until the page reloads
      }
    },
  ];
}

export function FloatingPanels({
  inspector,
  chips,
  selectionCount,
  task,
  locked,
  leftNotice,
  rightNotice,
}: {
  inspector: ReactNode;
  chips: ReactNode;
  selectionCount: number;
  task: boolean;
  locked: boolean;
  leftNotice: ReactNode;
  rightNotice: ReactNode;
}) {
  const [inspectorOpen, setInspectorOpen] = useRemembered("sca.floating.inspector");
  return (
    <div inert={locked} className={cn("pointer-events-none absolute inset-0 z-[5]", locked && "opacity-40")} data-testid="floating-panels">
      <div className="studio-selection-stack">
        <div className="studio-selection studio-float pointer-events-auto">
          {!task && <div className="scroll-row" data-testid="selection-kinds">{chips}</div>}
          <button type="button" aria-expanded={inspectorOpen} aria-controls="selection-inspector"
            title={t("inspector")} aria-label={inspectorOpen ? t("inspector") : t("Open the inspector")}
            onClick={() => setInspectorOpen(!inspectorOpen)}>
            <ScanSearch size={16} />
            <span>{t("inspector")}</span>{selectionCount > 0 && <b>{selectionCount}</b>}
          </button>
        </div>
        <div className="studio-selection-details">
          {rightNotice}
          {!task && leftNotice}
          <div id="selection-inspector" hidden={!inspectorOpen}
            className="studio-float pointer-events-auto relative min-h-0 overflow-auto"
            data-testid={inspectorOpen ? "floating-inspector" : undefined}>
            {inspectorOpen && <>
              {inspector}
              <button type="button" className="absolute right-1 top-1 flex size-7 items-center justify-center rounded-lg bg-popover text-muted-foreground hover:bg-muted"
                aria-label={t("Collapse the inspector")} title={t("Collapse the inspector")} onClick={() => setInspectorOpen(false)}>
                <X size={15} />
              </button>
            </>}
          </div>
        </div>
      </div>
    </div>
  );
}
