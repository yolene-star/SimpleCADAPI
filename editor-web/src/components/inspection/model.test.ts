import { describe, expect, it } from "vitest";
import { Box3, Vector3 } from "three";
import { componentId, offsets, sectionPlane, classify } from "./model";

const box = (x: number) => new Box3(new Vector3(x, 0, 0), new Vector3(x + 1, 1, 1));
const parts = new Map([["ground", box(-2)], ["head", box(1)]]);
describe("inspection transforms", () => {
  it("explodes at the top-level component, so nested bolts stay attached", () => {
    expect(componentId("node/lamp/head/bolt")).toBe("head");
    expect(componentId("node/lamp")).toBe("node/lamp");
  });
  it("converts CAD millimetres to scene metres once and keeps grounded parts still", () => {
    const vectors = offsets(parts, "auto", new Set(["ground"]), { head: [10, 20, 30], ground: [0, 5, 0] });
    expect(vectors.get("ground")!.length()).toBe(0);
    expect(vectors.get("head")!.toArray()).toEqual([.01, .02, .03]);
  });
  it("computes opposing displacements without changing either original bound", () => {
    const v = offsets(parts, "x", new Set());
    expect(v.get("head")!.x).toBeGreaterThan(0);
    expect(v.get("ground")!.x).toBe(-v.get("head")!.x);
    expect(parts.get("ground")).toEqual(box(-2));
    expect(offsets(parts, "z", new Set()).get("head")!.length()).toBe(0);
  });
  it("maintains the world-space cut when flipped", () => {
    const bounds = box(3);
    const point = new Vector3(3.4, 0, 0);
    expect(sectionPlane(bounds, "x", .4, false).distanceToPoint(point)).toBeCloseTo(0);
    expect(sectionPlane(bounds, "x", .4, true).distanceToPoint(point)).toBeCloseTo(0);
    expect(sectionPlane(bounds, "x", .4, true).distanceToPoint(bounds.min)).toBeGreaterThan(0);
  });
  it("labels unknown mesh changes without claiming a material difference", () => {
    const a = {key:"a", pose:"A"};
    expect(classify(a, {...a, pose:"B"})).toBe("moved");
    expect(classify(a, {...a, key:"b"})).toBe("uncertain");
    expect(classify(undefined, a)).toBe("added");
  });
});
