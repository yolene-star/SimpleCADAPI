import { expect, it } from "vitest";
import { SnapshotCache } from "./SnapshotCache";

it("evicts least recently viewed previews by byte size", () => {
  const cache = new SnapshotCache(10);
  const first = new ArrayBuffer(4);
  cache.put("a", first);
  cache.put("b", new ArrayBuffer(6));
  expect(cache.get("a")).toBe(first);
  cache.put("c", new ArrayBuffer(5));
  expect(cache.get("b")).toBeUndefined();
  expect(cache.get("a")).toBe(first);
  cache.put("d", new ArrayBuffer(10));
  expect(cache.get("c")).toBeUndefined();
  expect(cache.get("a")).toBeUndefined();
});

it("does not replace immutable entries or let oversized snapshots evict them", () => {
  const cache = new SnapshotCache(10);
  const original = new ArrayBuffer(8);
  cache.put("a", original);
  cache.put("a", new ArrayBuffer(5));
  cache.put("large", new ArrayBuffer(11));
  expect(cache.get("large")).toBeUndefined();
  expect(cache.get("a")).toBe(original);
});
