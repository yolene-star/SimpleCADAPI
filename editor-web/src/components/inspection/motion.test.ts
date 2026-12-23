import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { cycleValues, matchesTarget, motionIssue, motionMatrix, type Motion } from "./motion";

const motion: Motion = {duration: 10, joints: [
  {id: "rotate", label: "Wrist", kind: "revolute", axis: [0,0,1], origin: [100,0,0], min: 0, max: 90, rest: 0, phase: 0, targets: ["node/machine/wrist"]},
  {id: "slide", label: "Finger", kind: "prismatic", axis: [1,0,0], origin: [0,0,0], min: 0, max: 20, rest: 0, phase: 0, targets: ["node/machine/wrist/finger"]},
]};

describe("kinematic inspection", () => {
  it("matches exact nodes and descendants without matching a similarly named sibling", () => {
    expect(matchesTarget("node/a/carriage/finger", "node/a/carriage")).toBe(true);
    expect(matchesTarget("node/a/carriage2", "node/a/carriage")).toBe(false);
  });
  it("rotates downstream translation about its world rest-frame pivot", () => {
    const transform = motionMatrix("node/machine/wrist/finger", motion, {rotate: 90, slide: 20});
    const result = new THREE.Vector3(.1, 0, 0).applyMatrix4(transform);
    expect(result.x).toBeCloseTo(.1); expect(result.y).toBeCloseTo(.02);
    expect(new THREE.Vector3().applyMatrix4(motionMatrix("node/machine/base", motion, {rotate: 90})).length()).toBe(0);
  });
  it("clamps manual values and preserves the authored pose on reset", () => {
    expect(motionMatrix("node/machine/wrist/finger", motion, {slide: 100}).elements[12]).toBeCloseTo(.02);
    expect(motionMatrix("node/machine/wrist/finger", motion, {}).equals(new THREE.Matrix4())).toBe(true);
  });
  it("loops continuously through rest and rejects stale target paths", () => {
    expect(cycleValues(motion, 0)).toEqual(cycleValues(motion, 1));
    expect(cycleValues(motion, .5).rotate).toBeCloseTo(90);
    expect(motionIssue(motion, ["node/machine/wrist/finger"])).toBe("");
    expect(motionIssue(motion, ["node/another/base"])).toContain("targets");
  });
  it("animates joints whose rest is at the upper limit or inside their travel", () => {
    const upper = {...motion, joints: [{...motion.joints[0], rest: 90}]};
    expect(cycleValues(upper, .5).rotate).toBeCloseTo(0);
    expect(cycleValues(upper, 1).rotate).toBe(90);
    const centered = {...motion, joints: [{...motion.joints[0], min: -90, rest: 0}]};
    expect(cycleValues(centered, .25).rotate).toBeCloseTo(-90);
    expect(cycleValues(centered, .75).rotate).toBeCloseTo(90);
    expect(cycleValues(centered, 1).rotate).toBe(0);
  });
});
