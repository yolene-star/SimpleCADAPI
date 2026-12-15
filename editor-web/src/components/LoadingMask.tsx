import { useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { t } from "@/i18n";

/** Avoid flashing the status for short rebuilds. */
export function LoadingMask({ active, message }: { active: boolean; message: string }) {
  const DELAY_MS = 250;
  const [visible, setVisible] = useState(false);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!active) {
      setVisible(false);
      setElapsed(0);
      return;
    }
    const started = Date.now();
    const show = window.setTimeout(() => setVisible(true), DELAY_MS);
    const tick = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    return () => {
      window.clearTimeout(show);
      window.clearInterval(tick);
    };
  }, [active]);

  if (!active || !visible) return null;
  const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const seconds = String(elapsed % 60).padStart(2, "0");
  return (
    <div className="studio-loading" role="status" data-testid="model-loading">
      <div className="studio-float flex max-w-[90%] items-center gap-3 px-4 py-3">
        <LoaderCircle aria-hidden className="size-[18px] shrink-0 text-name motion-safe:animate-spin" />
        <span className="min-w-0 break-words text-[13px] font-medium">
          {message === "connecting" ? t("Connecting…") : message || t("loading")}
        </span>
        <span aria-hidden className="text-xs tabular-nums text-muted-foreground">{minutes}:{seconds}</span>
      </div>
    </div>
  );
}
