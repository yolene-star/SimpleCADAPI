import { useI18n } from "@/i18n";
import { type Check } from "@/lib/history";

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
