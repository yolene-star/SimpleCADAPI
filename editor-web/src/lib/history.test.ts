import { describe, expect, it } from "vitest";
import { branchRows, timeline, toggleCompare, type Version } from "./history";

function node(id: string, parent: string | null, branch = "main", kind: Version["kind"] = "auto") {
  return { id, parent, branch, kind, name: "", created: "2026-01-01T00:00:0" + id + "Z" } as Version;
}

const versions = [node("5", "2", "alt"), node("1", null), node("2", "1"), node("3", "2"), node("4", "3", "main", "backup")];

describe("history navigation", () => {
  it("walks ancestors across branch points without showing another route", () => {
    expect(timeline(versions, "5").map(v => v.id)).toEqual(["5", "2", "1"]);
    expect(timeline(versions, "2").map(v => v.id)).toEqual(["2", "1"]);
    expect(timeline(versions, null)).toEqual([]);
  });
  it("indents only forks, hides collapsed descendants and keeps backups out", () => {
    expect(branchRows(versions, new Set()).map(r => [r.version.id, r.depth])).toEqual([
      ["1", 0], ["2", 0], ["3", 1], ["5", 1],
    ]);
    expect(branchRows(versions, new Set(["2"])).map(r => r.version.id)).toEqual(["1", "2"]);
  });
  it("preserves the order in which the two sides were chosen", () => {
    expect(toggleCompare(["1"], "2")).toEqual(["1", "2"]);
    expect(toggleCompare(["1", "2"], "2")).toEqual(["1"]);
    expect(toggleCompare(["1", "2"], "3")).toEqual(["1", "2"]);
  });
});
