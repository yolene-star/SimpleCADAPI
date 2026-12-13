import { useState } from "react";
import { History as HistoryIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { HistoryPanel } from "./HistoryPanel";
export function HistoryTools({ notebook, revision, pending, locked }: {
  notebook: string | null;
  revision: number;
  pending: boolean;
  locked: boolean;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="ghost" className="shrink-0 px-1.5" size="sm" disabled={locked || !notebook} title={t("Design history")} aria-label={t("Design history")}
        onClick={() => setOpen(true)} data-testid="history-open">
        <HistoryIcon /><span className="hidden @[360px]:inline">{t("History")}</span>
      </Button>
      {open && <HistoryPanel revision={revision} pending={pending} onClose={() => setOpen(false)} />}
    </>
  );
}
