import { projectFetch } from "@/lib/project";
export type ModelOption = { id: string; name: string; efforts: string[]; default_effort: string | null };
export type Catalog = { models: ModelOption[]; default: string | null };

export function modelFields(model: ModelOption | undefined, effort: string) {
  if (!model) return {};
  return model.efforts.includes(effort) ? { model: model.id, effort } : { model: model.id };
}

export async function loadCatalog(signal: AbortSignal): Promise<Catalog> {
  const data = await cloud<Catalog>("models", {}, signal);
  if (!Array.isArray(data?.models) || !data.models.every(m =>
    typeof m?.id === "string" && m.id && typeof m.name === "string" &&
    Array.isArray(m.efforts) && m.efforts.every(e => typeof e === "string") &&
    (m.default_effort == null || typeof m.default_effort === "string")
  )) throw new Error("INVALID_CATALOG");
  return data;
}

export type Thread = { id: string; title: string };
export type Message = {
  effort?: string | null;
  model_name?: string | null;
  id: string; seq: number; role: "assistant" | "user"; status: string;
  parts: { id: string; type: string; state: string; content: {
    text?: string; name?: string; input?: { question?: string };
  } }[];
};

export async function cloud<T>(action: string, body: object, signal?: AbortSignal): Promise<T> {
  const res = await projectFetch("/api/physpace/" + action, {
    method: "POST", signal, headers: { "Content-Type": "application/json", "X-SCA-Chat": "1" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || String(res.status));
  return data;
}

export function messageText(m: Message) {
  return m.parts.flatMap(p => {
    if (p.type === "text" || p.type === "notice") return p.content.text ?? [];
    if (p.type === "tool" && p.state === "waiting_user") return p.content.input?.question ?? [];
    return [];
  }).join("\n");
}

// Re-read the unfinished tail because streaming messages keep the same sequence number.
export type Checkpoint = {id: string; text: string};
export async function readMessages(thread: string, previous: Message[], signal: AbortSignal,
  onCheckpoint?: (task: Checkpoint | null) => void) {
  const rows = previous.slice();
  const first = rows.findIndex(m => m.status === "streaming" || m.status === "queued");
  if (first >= 0) rows.splice(first);
  let after = rows.at(-1)?.seq ?? 0;
  for (;;) {
    const page = await cloud<{ items: Message[]; next_after_seq: number | null; checkpoint?: Checkpoint }>("messages", { thread, after }, signal);
    if (!signal.aborted) onCheckpoint?.(page.checkpoint ?? null);
    rows.push(...page.items);
    if (!page.next_after_seq || page.next_after_seq <= after) return rows;
    after = page.next_after_seq;
  }
}

type Delta = {progress?: string; tool?: string; text?: string; reasoning?: string; model?: string; error?: string; done?: boolean; items?: Message[]};

export async function streamReply(body: object, signal: AbortSignal, receive: (part: Delta) => void) {
  const res = await projectFetch("/api/physpace/stream", {
    method: "POST", signal, headers: { "Content-Type": "application/json", "X-SCA-Chat": "1" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(error.error || String(res.status));
  }
  if (!res.body) throw new Error("EMPTY_RESPONSE");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) throw new Error("INCOMPLETE_RESPONSE");
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop()!;
      for (const line of lines) {
        if (!line.trim()) continue;
        const chunk: Delta = JSON.parse(line);
        if (chunk.error) throw new Error(chunk.error);
        if (chunk.done) return chunk.items;
        receive(chunk);
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
