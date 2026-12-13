import { useState } from "react";
import { ChevronDown, ChevronUp, LoaderCircle } from "lucide-react";

import { useI18n } from "@/i18n";
import { type Check, type Comparison } from "@/lib/history";
import { cn } from "@/lib/utils";

function format(value: number | boolean | null | undefined) {
  if (typeof value === "number") return value.toLocaleString(undefined, { maximumFractionDigits: 6 });
  return value == null ? "—" : String(value);
}

export function CheckSummary({ check }: { check?: Check | null }) {
  const { t } = useI18n();
  if (!check) return <span className="text-muted-foreground">{t("Unchecked")}</span>;
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      <span className={check.valid ? "text-pass" : "text-fail"}>
        {check.valid ? t("Valid geometry") : check.error || t("Check failed")}
      </span>
      {check.volume != null && <span>{t("Volume")} {format(check.volume)} mm³</span>}
      {check.area != null && <span>{t("Area")} {format(check.area)} mm²</span>}
      {check.bounds?.length === 6 && (
        <span>{t("Size")} {check.bounds.slice(3).map((v, i) => format(v - check.bounds[i])).join(" × ")} mm</span>
      )}
    </div>
  );
}

export function ComparisonDetails({ report, error }: { report?: Comparison; error?: string }) {
  const { t } = useI18n();
  const [tab, setTab] = useState("params");
  const [expanded, setExpanded] = useState(true);
  const geometry = report?.geometry;
  const tabs = [
    ["params", t("Parameters"), report?.params.length],
    ["files", t("Source files"), report?.files.length],
    ["operations", t("Operations"), geometry?.operations?.length],
    ["parts", t("Geometry"), geometry?.parts?.length],
    ["checks", t("Checks"), undefined],
  ] as const;
  const items = tab === "parts" ? geometry?.parts : geometry?.operations;
  const empty = <p className="text-muted-foreground">{t("No changes")}</p>;
  if (!report && !error) return (
    <p role="status" className="flex shrink-0 items-center gap-2 border-t-2 px-4 py-2">
      <LoaderCircle className="size-3.5 animate-spin" /> {t("Measuring both versions…")}
    </p>
  );
  return (
    <section className="shrink-0 border-t-2 bg-background text-xs">
      {error && <p role="alert" className="max-h-16 overflow-auto px-4 py-1 text-fail">{error}</p>}
      {report && <>
        <nav className="flex items-center gap-1 overflow-x-auto border-b px-2">
          {tabs.map(([key, label, count]) => (
            <button key={key} className={cn("shrink-0 border-b-2 border-transparent px-2 py-2 font-semibold hover:text-name",
              expanded && tab === key && "border-primary text-name")} aria-pressed={expanded && tab === key}
              onClick={() => { setTab(key); setExpanded(tab !== key || !expanded); }}>
              {label} {count != null && <span className="text-muted-foreground">{count}</span>}
            </button>
          ))}
          <button className="ml-auto px-2 py-1" aria-expanded={expanded} aria-label={t("Toggle comparison details")}
            onClick={() => setExpanded(!expanded)}>{expanded ? <ChevronDown size={16} /> : <ChevronUp size={16} />}</button>
        </nav>
        {expanded && (
          <div className="h-[min(24vh,210px)] overflow-auto p-3">
            {tab === "params" && (report.params.length ? (
              <table className="w-full text-left">
                <thead className="text-muted-foreground"><tr><th>{t("Parameter")}</th><th>A</th><th>B</th><th>Δ</th></tr></thead>
                <tbody>{report.params.map(({ name, before, after, unit }) => (
                  <tr key={name} className="border-t">
                    <th className="py-1 text-name">{name} {unit}</th><td>{format(before)}</td><td>{format(after)}</td>
                    <td>{typeof after === "number" && typeof before === "number" ? format(after - before)
                      : before == null ? t("Added") : after == null ? t("Removed") : "—"}</td>
                  </tr>
                ))}</tbody>
              </table>
            ) : empty)}
            {tab === "files" && (report.files.length ? report.files.map(({ path, diff }) => (
              <details key={path} open className="pb-2">
                <summary className="cursor-pointer bg-secondary p-1 font-semibold">{path}</summary>
                <pre>{diff.split("\n").map((line, index) => (
                  <span key={index} className={cn("block min-h-4", line.startsWith("+") && "text-pass", line.startsWith("-") && "text-fail", line.startsWith("@@") && "text-name")}>{line}</span>
                ))}</pre>
              </details>
            )) : empty)}
            {(tab === "parts" || tab === "operations") && <>
              {(geometry?.reason || geometry?.error) && <p className="mb-1 text-focus">{geometry.reason || geometry.error}</p>}
              {tab === "parts" && geometry?.volumes && (
                <div className="mb-2 flex flex-wrap gap-4">
                  <span className="text-pass">{t("Added")} {format(geometry.volumes.added)} mm³</span>
                  <span className="text-fail">{t("Removed")} {format(geometry.volumes.removed)} mm³</span>
                  <span>{t("Common")} {format(geometry.volumes.common)} mm³</span>
                </div>
              )}
              {items?.map((row, index) => (
                <div key={index} className="flex gap-3 border-b py-1">
                  <span className={cn("min-w-24 font-semibold", { added: "text-pass", removed: "text-fail", uncertain: "text-focus", modified: "text-name", moved: "text-name" }[row.status])}>
                    {t(row.status)}
                  </span>
                  <span className="break-all">{"op" in row && String(row.op)} {row.id}</span>
                </div>
              ))}
              {!items?.length && (tab === "operations" || !geometry?.volumes) && (items ? empty : <p>{t("No report available")}</p>)}
            </>}
            {tab === "checks" && [report.leftCheck, report.rightCheck].map((check, index) => (
              <div key={index} className="flex gap-4 border-b py-2"><b>{index === 0 ? "A" : "B"}</b><CheckSummary check={check} /></div>
            ))}
          </div>
        )}
      </>}
    </section>
  );
}
