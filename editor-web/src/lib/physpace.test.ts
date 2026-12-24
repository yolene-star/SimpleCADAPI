import { afterEach, expect, it, vi } from "vitest";
import { streamReply, modelFields, loadCatalog, messageText, readMessages, type Message } from "./physpace";

afterEach(() => { vi.unstubAllGlobals(); });

it("refreshes an unfinished answer before appending new pages", async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [{ seq: 2, status: "completed" }], next_after_seq: 2 }))
    .mockResolvedValueOnce(Response.json({ items: [{ seq: 3 }], next_after_seq: null }));
  vi.stubGlobal("fetch", fetcher);
  const rows = await readMessages("chat", [{seq:1,status:"delivered"}, {seq:2,status:"streaming"}] as Message[], new AbortController().signal);
  expect(rows.map(r => r.seq)).toEqual([1,2,3]);
  expect(fetcher.mock.calls.map(c => JSON.parse(c[1].body).after)).toEqual([1,2]);
});

it("renders the answer and pending question without raw tool payloads", () => {
  expect(messageText({parts:[
    {type:"text",content:{text:"Done"}},
    {type:"tool",state:"waiting_user",content:{input:{question:"Size?"}}},
    {type:"reasoning",content:{text:"hidden"}},
  ]} as Message)).toBe("Done\nSize?");
});

it("only sends options supported by the selected model", () => {
  const model = { id: "provider/flash.v4", name: "Flash", efforts: ["low"], default_effort: "low" };
  expect(modelFields(undefined, "low")).toEqual({});
  expect(modelFields(model, "low")).toEqual({model: model.id, effort: "low"});
  expect(modelFields(model, "")).toEqual({model: model.id});
  expect(modelFields({...model, efforts: []}, "low")).toEqual({model: model.id});
});

it("distinguishes an empty catalog from invalid data and network failure", async () => {
  const signal = new AbortController().signal;
  const empty = {models: [], default: null};
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(empty))
    .mockResolvedValueOnce(Response.json({models: [{}]})).mockRejectedValueOnce(new Error("offline")));
  await expect(loadCatalog(signal)).resolves.toEqual(empty);
  await expect(loadCatalog(signal)).rejects.toThrow("INVALID_CATALOG");
  await expect(loadCatalog(signal)).rejects.toThrow("offline");
});

it("decodes split UTF-8 stream lines and rejects missing completion", async () => {
  const bytes = new TextEncoder().encode('{"text":"台灯"}\n{"reasoning":"尺寸"}\n{"done":true}\n');
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(new ReadableStream({
    start(controller) {
      controller.enqueue(bytes.slice(0, 10));
      controller.enqueue(bytes.slice(10));
      controller.close();
    },
  }))).mockResolvedValueOnce(new Response('{"text":"partial"}\n')));
  const receive = vi.fn();
  const signal = new AbortController().signal;
  await streamReply({}, signal, receive);
  expect(receive.mock.calls).toEqual([[{text:"台灯"}], [{reasoning:"尺寸"}]]);
  await expect(streamReply({}, signal, receive)).rejects.toThrow("INCOMPLETE_RESPONSE");
});

it("loads a saved Agent checkpoint separately from completed messages", async () => {
  const checkpoint = {id: "request", text: "Build"};
  const restore = vi.fn();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({items: [], checkpoint})));
  expect(await readMessages("chat", [], new AbortController().signal, restore)).toEqual([]);
  expect(restore).toHaveBeenCalledWith(checkpoint);
});
