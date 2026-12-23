import * as THREE from "three";

export type Joint = {
  id: string; label: string; kind: "revolute" | "prismatic";
  axis: [number, number, number]; origin: [number, number, number];
  min: number; max: number; rest: number; targets: string[]; phase: number;
};
export type Motion = { duration: number; joints: Joint[] };

export function matchesTarget(id: string, target: string) { return id === target || id.startsWith(target + "/"); }

export function motionIssue(motion: Motion, ids: string[]): string {
  if (!motion || !Number.isFinite(motion.duration) || motion.duration < .1 || !Array.isArray(motion.joints) || !motion.joints.length || motion.joints.length > 64) return "Invalid motion data";
  const seen = new Set<string>();
  for (const joint of motion.joints) {
    if (!joint || typeof joint.id !== "string" || !joint.id || !Array.isArray(joint.axis) || joint.axis.length !== 3
      || !Array.isArray(joint.origin) || joint.origin.length !== 3 || !Array.isArray(joint.targets)
      || joint.targets.some(t => typeof t !== "string") || seen.has(joint.id) || ![joint.min, joint.max, joint.rest, joint.phase, ...joint.axis, ...joint.origin].every(Number.isFinite)
      || joint.min >= joint.max || joint.rest < joint.min || joint.rest > joint.max
      || new THREE.Vector3(...joint.axis).lengthSq() < 1e-12 || !["revolute", "prismatic"].includes(joint.kind)) return "Invalid motion data";
    seen.add(joint.id);
    if (!joint.targets.length || joint.targets.some(target => !ids.some(id => matchesTarget(id, target)))) return "Motion targets do not match this model";
  }
  return "";
}

export function cycleValues(motion: Motion, fraction: number): Record<string, number> {
  return Object.fromEntries(motion.joints.map(j => {
    // Start/end at the authored rest pose; phase changes speed without breaking the loop.
    const u = fraction + j.phase * Math.sin(2 * Math.PI * fraction) / (2 * Math.PI);
    if (fraction % 1 === 0) return [j.id, j.rest];
    const middle = (j.min + j.max) / 2, amplitude = (j.max - j.min) / 2;
    const start = Math.acos(THREE.MathUtils.clamp((j.rest - middle) / amplitude, -1, 1));
    return [j.id, THREE.MathUtils.clamp(middle + amplitude * Math.cos(2 * Math.PI * u + start), j.min, j.max)];
  }));
}

/** World rest-frame transforms, ancestor first. A parent's targets include all
 * its moving descendants. Limits are enforced for both typed and animated values. */
export function motionMatrix(id: string, motion: Motion, values: Record<string, number>) {
  const result = new THREE.Matrix4();
  for (const joint of motion.joints) {
    if (!joint.targets.some(target => matchesTarget(id, target))) continue;
    const value = values[joint.id] ?? joint.rest;
    const delta = THREE.MathUtils.clamp(Number.isFinite(value) ? value : joint.rest, joint.min, joint.max) - joint.rest;
    const axis = new THREE.Vector3(...joint.axis).normalize();
    if (joint.kind === "prismatic") {
      result.multiply(new THREE.Matrix4().makeTranslation(axis.multiplyScalar(delta / 1000)));
    } else {
      const origin = new THREE.Vector3(...joint.origin).multiplyScalar(.001);
      result.multiply(new THREE.Matrix4().makeTranslation(origin))
        .multiply(new THREE.Matrix4().makeRotationAxis(axis, THREE.MathUtils.degToRad(delta)))
        .multiply(new THREE.Matrix4().makeTranslation(origin.negate()));
    }
  }
  return result;
}
