import { projectFetch, projectUrl } from "@/lib/project";
/** Design history has its own immutable ids. Editor preview revisions restart with the server. */
import { createContext } from "react";
import { t } from "@/i18n";

// A drag may publish many previews but only its final result is a version.
export const HistoryDrag = createContext<(active: boolean) => void>(() => {});

export type Check = {
  valid: boolean;
  kind: string;
  volume: number;
  area: number;
  bounds: number[];
  ground?: string[];
  explode?: Record<string, number[]>;
  error?: string;
};

export type Version = {
  id: string;
  parent: string | null;
  name: string;
  branch: string;
  created: string;
  kind: "auto" | "named" | "backup";
  source: string;
  summary: string;
  session?: string;
  message?: string;
  params: Record<string, number | boolean>;
  units?: Record<string, string>;
  changedFiles?: string[];
  check: Check | null;
  thumbnail: boolean;
};

export type History = {
  current: string | null;
  branch: string;
  notebook: string;
  branches: { name: string; head: string }[];
  versions: Version[];
  events: { error: string; created: string }[];
};

export function versionName(v: Version) {
  return v.name || v.id.slice(0, 8);
}

function parameterValue(value: number | boolean, unit?: string) {
  if (typeof value === "boolean") return value ? t("Enabled") : t("Disabled");
  return unit ? `${value} ${unit}` : String(value);
}

function shortList(items: string[]) {
  return items.length === 1 ? items[0] : t("{{first}} +{{count}} more", { first: items[0], count: items.length - 1 });
}

/** Build a subject from the direct parent, regardless of the active branch or list order. */
export function versionSubject(version: Version, parent?: Version): string {
  const note = version.summary.split(/\r?\n/).map(line => line.trim()).find(Boolean);
  if (note) return note;
  if (!version.parent) return t("Initial version");
  if (!parent) return t("Saved model snapshot");

  const changes: string[] = [];
  for (const name of new Set([...Object.keys(version.params), ...Object.keys(parent.params)])) {
    const before = parent.params[name];
    const after = version.params[name];
    const beforeUnit = parent.units?.[name];
    const afterUnit = version.units?.[name];
    if (before === after && beforeUnit === afterUnit) continue;
    if (before === undefined) {
      changes.push(t("Add {{name}} = {{value}}", { name, value: parameterValue(after, afterUnit) }));
    } else if (after === undefined) {
      changes.push(t("Remove {{name}}", { name }));
    } else {
      changes.push(`${name} ${parameterValue(before, beforeUnit === afterUnit ? undefined : beforeUnit)} → ${parameterValue(after, afterUnit)}`);
    }
  }
  if (changes.length) return shortList(changes);
  if (version.changedFiles?.length) {
    return t("Update {{files}}", { files: shortList(version.changedFiles) });
  }
  return t("Saved model snapshot");
}

export type Comparison = {
  params: { name: string; before?: number | boolean; after?: number | boolean; unit?: string }[];
  files: { path: string; diff: string }[];
  leftCheck?: Check;
  rightCheck?: Check;
  geometry?: {
    mode: string;
    reason?: string;
    error?: string;
    parts?: { id: string; status: string }[];
    operations?: { id: string; op: string; status: string }[];
    volumes?: { added: number; removed: number; common: number };
  };
  meshes?: Partial<Record<"added" | "removed" | "common", string>>;
};

export function timeline(versions: Version[], current: string | null): Version[] {
  const nodes = new Map(versions.map(v => [v.id, v]));
  const result: Version[] = [];
  while (current && nodes.has(current)) {
    const version = nodes.get(current)!;
    nodes.delete(current);
    result.push(version);
    current = version.parent;
  }
  return result;
}

export type HistoryRow = { version: Version; depth: number; children: number; fork: boolean };

/** Preorder, with branch-length-independent indentation. A long linear history must fit the same sidebar. */
export function branchRows(versions: Version[], folded: Set<string>): HistoryRow[] {
  const children = new Map<string | null, Version[]>();
  const nodes = versions.filter(v => v.kind !== "backup").sort((a, b) => a.created.localeCompare(b.created));
  const ids = new Set(nodes.map(v => v.id));
  for (const v of nodes) {
    const key = v.parent && ids.has(v.parent) ? v.parent : null;
    const siblings = children.get(key) ?? [];
    siblings.push(v);
    children.set(key, siblings);
  }
  const rows: HistoryRow[] = [];
  const stack = (children.get(null) ?? []).map(version => ({ version, depth: 0, fork: false })).reverse();
  while (stack.length) {
    const row = stack.pop()!;
    const next = children.get(row.version.id) ?? [];
    rows.push({ ...row, children: next.length });
    if (folded.has(row.version.id)) continue;
    const fork = next.length > 1;
    for (let i = next.length - 1; i >= 0; i--) {
      stack.push({ version: next[i], depth: row.depth + Number(fork), fork });
    }
  }
  return rows;
}

export function toggleCompare(ids: string[], id: string): string[] {
  if (ids.includes(id)) return ids.filter(item => item !== id);
  return ids.length === 2 ? ids : [...ids, id];
}

async function checked(url: string, options?: RequestInit) {
  const response = await projectFetch(url, { cache: "no-store", ...options });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.error || `${response.status} ${response.statusText}`);
  }
  return response;
}

export async function getHistory(signal: AbortSignal): Promise<History> {
  return (await checked("/api/history", { signal })).json();
}

export type WriteResult = { confirmFiles?: string[]; check?: Check };

export async function historyCommand<T = WriteResult>(
  history: History, route: string, payload: object, method = "POST", signal?: AbortSignal,
): Promise<T> {
  const response = await checked("/api/" + route, {
    method,
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload, notebook: history.notebook, expected: history.current, expectedBranch: history.branch,
    }),
  });
  return response.json();
}

export function versionUrl(id: string, asset: "preview" | "step" | "sources" | "thumbnail"): string {
  return projectUrl(`/api/history/${encodeURIComponent(id)}/${asset}`);
}

export async function previewBytes(url: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  return (await checked(url, { signal })).arrayBuffer();
}
