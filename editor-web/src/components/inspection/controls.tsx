import { useEffect, useRef, useState, type ReactNode } from "react";

export function Numeric({ label, value, change, min, max, step = .1 }: {
  label: string; value: number; change: (value: number) => void; min?: number; max?: number; step?: number;
}) {
  const [text, setText] = useState(String(Number(value.toFixed(4))));
  const editing = useRef(false);
  useEffect(() => {if (!editing.current) setText(String(Number(value.toFixed(4))));}, [value]);
  const clean = (n: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, n));
  return <label className="flex min-w-0 items-center justify-between gap-2 text-xs">
    <span>{label}</span><input aria-label={label} type="number" className="w-20 min-w-0 rounded border border-input bg-background px-1.5 py-1 tabular-nums"
      value={text} min={min} max={max} step={step} onFocus={() => {editing.current = true;}}
      onBlur={() => {editing.current = false; const n = Number(text); if (text.trim() && Number.isFinite(n)) {change(clean(n)); setText(String(clean(n)));} else setText(String(value));}}
      onKeyDown={e => {if (e.key === "Enter") e.currentTarget.blur();}}
      onChange={e => {
        setText(e.target.value);
        const n = e.target.valueAsNumber;
        if (e.target.value.trim() && Number.isFinite(n)) change(clean(n));
      }}/>

  </label>;
}

export function VectorFields({ label, value, change, min, max }: {
  label: string; value: number[]; change: (value: [number, number, number]) => void; min?: number; max?: number;
}) {
  return <fieldset className="grid gap-1.5"><legend className="mb-1 text-xs text-muted-foreground">{label}</legend>
    {(["X", "Y", "Z"] as const).map((axis, i) => <Numeric key={axis} label={`${label} ${axis}`} value={value[i]} min={min} max={max}
      change={n => change(value.map((v, j) => i === j ? n : v) as [number, number, number])}/>)}</fieldset>;
}

export function ToolSection({ title, children }: { title: string; children: ReactNode }) {
  return <div className="grid gap-3 border-b p-3"><strong>{title}</strong>{children}</div>;
}
