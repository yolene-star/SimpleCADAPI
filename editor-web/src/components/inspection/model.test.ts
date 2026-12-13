import { describe, expect, it } from "vitest";
import { Box3, Vector3 } from "three";
import { componentId, explosionPath, offsets, sectionPlane, classify } from "./model";

const box = (x: number) => new Box3(new Vector3(x, 0, 0), new Vector3(x + 1, 1, 1));
const parts = new Map([["ground", box(-2)], ["head", box(1)]]);
describe("inspection transforms", () => {
  it("explodes at the top-level component, so nested bolts stay attached", () => {
    expect(componentId("node/lamp/head/bolt")).toBe("head");
    expect(componentId("node/lamp")).toBe("node/lamp");
  });
  it("lifts a recessed button out of its seat and keeps the lamp stack in order", () => {
    const lamp = new Map([
      ["base", new Box3(new Vector3(-60, -60, 0), new Vector3(60, 60, 12))],
      ["button", new Box3(new Vector3(-9, -39, 8), new Vector3(9, -21, 14))],
      ["stem", new Box3(new Vector3(-6, 0, 12), new Vector3(6, 12, 187))],
      ["shade", new Box3(new Vector3(-74, -10, 116), new Vector3(74, 10, 257))],
    ]);
    const v = offsets(lamp, "auto", new Set(["base"]));
    expect(v.get("base")!.length()).toBe(0);
    for (const d of v.values()) expect([d.x, d.y]).toEqual([0, 0]);
    expect(v.get("button")!.z).toBeGreaterThan(4);
    expect(v.get("stem")!.z).toBeGreaterThan(v.get("button")!.z);
    expect(v.get("shade")!.z - v.get("stem")!.z).toBeGreaterThan(71);
    for (let n = 0; n <= 100; n++) {
      const lifted = [...lamp].map(([key, b]) => b.clone().translate(v.get(key)!.clone().multiplyScalar(n / 100)));
      const heights = lifted.map(b => b.getCenter(new Vector3()).z);
      expect(heights).toEqual([...heights].sort((a,b) => a-b));
      expect(lifted[1].min.z).toBeGreaterThanOrEqual(8);
      expect(lifted[2].min.z).toBeGreaterThanOrEqual(lifted[0].max.z);
    }
  });
  it("separates aligned components on each explicit axis and lifts a recessed button before sliding", () => {
    const lamp = new Map([
      ["base", new Box3(new Vector3(-60, -60, 0), new Vector3(60, 60, 12))],
      ["button", new Box3(new Vector3(-9, -39, 8), new Vector3(9, -21, 14))],
      ["stem", new Box3(new Vector3(-6, 0, 12), new Vector3(6, 12, 187))],
      ["shade", new Box3(new Vector3(-74, -18, 116), new Vector3(74, 0, 257))],
    ]);
    for (const axis of ["x", "y", "z"] as const) {
      const path = explosionPath(lamp, axis, new Set(["base"]));
      const end = path(1);
      expect(end).toEqual(explosionPath(new Map([...lamp].reverse()), axis, new Set(["base"]))(1));
      expect(new Set([...end.values()].map(v => v[axis])).size).toBe(4);
      for (const d of end.values()) expect(d.length()).toBeCloseTo(Math.abs(d[axis]));
      for (let n = 0; n <= 100; n++) {
        const sample = path(n / 100);
        expect(sample.get("base")!.length()).toBe(0);
        const button = sample.get("button")!;
        if (axis !== "z" && Math.abs(button[axis]) > 0 && Math.abs(button[axis] - 30 * Number(axis === "y")) < 69)
          expect(button.z).toBeGreaterThanOrEqual(4);
        const heights = [...lamp].map(([id, box]) => box.getCenter(new Vector3()).z + sample.get(id)!.z);
        expect(heights).toEqual([...heights].sort((a,b) => a-b));
      }
      for (const d of path(0).values()) expect(d.length()).toBe(0);
    }
  });
  it("does not pull a seated button sideways when a lateral bracket is present", () => {
    const groups = new Map([
      ["base", new Box3(new Vector3(-60, -60, 0), new Vector3(60, 60, 12))],
      ["button", new Box3(new Vector3(-9, -39, 8), new Vector3(9, -21, 14))],
      ["bracket", new Box3(new Vector3(-10, -80, 0), new Vector3(10, -60, 12))],
    ]);
    const v = offsets(groups, "auto", new Set(["base"]));
    expect(v.get("button")!.y).toBe(0);
    expect(v.get("button")!.z).toBeGreaterThan(4);
    expect(v.get("bracket")!.y).toBeLessThan(0);
    expect(v.get("bracket")!.z).toBe(0);
  });
  it("preserves every separating axis with multiple pins and repeated levels", () => {
    const assembly = new Map([["a", box(-3)], ["b", box(0)], ["c", box(1)], ["d", box(2)], ["e", box(4)], ["f", box(4)]]);
    for (const mode of ["auto", "x", "y", "z"] as const) {
      const v = offsets(assembly, mode, new Set(["b", "d"]));
      for (const id of ["b", "c", "d"]) expect(v.get(id)!.length()).toBe(0);
      expect(v.get("e")).toEqual(v.get("f"));
      const travel = [...assembly.keys()].map(id => v.get(id)!.x);
      expect(travel).toEqual([...travel].sort((a,b) => a-b));
      if (mode === "x" || mode === "auto") {
        expect(travel[0]).toBeLessThan(0);
        expect(travel[4]).toBeGreaterThan(0);
      }
    }
  });
  it("computes opposing displacements without changing either original bound", () => {
    const v = offsets(parts, "x", new Set());
    expect(v.get("head")!.x).toBeGreaterThan(0);
    expect(v.get("ground")!.x).toBe(-v.get("head")!.x);
    expect(parts.get("ground")).toEqual(box(-2));
    const z = offsets(parts, "z", new Set());
    expect(z.get("head")!.z).toBeGreaterThan(0);
    expect(z.get("ground")!.z).toBe(-z.get("head")!.z);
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
