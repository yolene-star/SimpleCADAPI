import { describe, expect, it } from "vitest";
import { branchRows, timeline, toggleCompare, versionSubject, type Version } from "./history";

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


describe("version subjects", () => {
  const base = { ...node("1", null), summary: "", params: { BUTTON_D: 18 }, units: { BUTTON_D: "mm" } };
  const fork = { ...base, ...node("5", "1", "alt"), params: { BUTTON_D: 28 } };

  it("describes the fork's change relative to its parent", () => {
    expect(versionSubject(fork, base)).toBe("BUTTON_D 18 → 28 mm");
  });
  it("uses the first nonempty line of a multiline design note", () => {
    expect(versionSubject({ ...fork, summary: "  \n  Enlarge the button  \nMore details" }, base)).toBe("Enlarge the button");
  });
  it("summarizes additions and removals, including boolean values", () => {
    expect(versionSubject({ ...fork, params: { LIT: false }, units: {} }, base)).toBe("Add LIT = Disabled +1 more");
    expect(versionSubject({ ...fork, params: {}, units: {} }, base)).toBe("Remove BUTTON_D");
  });
  it("uses changed files when the parameters match and handles older records", () => {
    const unchanged = { ...base, ...node("2", "1") };
    expect(versionSubject(base)).toBe("Initial version");
    expect(versionSubject({ ...unchanged, changedFiles: ["shade.py", "stem.py"] }, base)).toBe("Update shade.py +1 more");
    expect(versionSubject(unchanged, base)).toBe("Saved model snapshot");
    expect(versionSubject(unchanged)).toBe("Saved model snapshot");
  });
});
