import type { Appearance } from "@/scene/appearance";
import * as THREE from "three";
import { parsePreview, isSurfaceNode, type PreviewPart } from "@/lib/preview";
import { placementMatrix } from "@/scene/cad-three";

export type Axis = "x" | "y" | "z";
export type Snapshot = { id: string; name: string; bytes: ArrayBuffer; ground?: string[] };

export function componentId(node: string) {
  return node.split("/")[2] || node;
}

const axes: Axis[] = ["x", "y", "z"];

/** Each layer gets a translation, never a scale or rotation. Translation must
 * be nondecreasing in the original coordinate on EACH axis. Then even during
 * interpolation a separating plane between two boxes cannot disappear. */
export function offsets(bounds: Map<string, THREE.Box3>, direction: Axis | "auto", fixed: Set<string>) {
  const result = new Map<string, THREE.Vector3>();
  const envelope = new THREE.Box3();
  const parts = Array.from(bounds, ([id, box]) => {
    envelope.union(box);
    result.set(id, new THREE.Vector3());
    return { id, box, center: box.getCenter(new THREE.Vector3()), size: box.getSize(new THREE.Vector3()) };
  });
  if (parts.length < 2) return result;
  const span = envelope.getSize(new THREE.Vector3()).length();
  const tolerance = span * 1e-6;
  const anchors = parts.filter(p => fixed.has(p.id));
  const middle = envelope.getCenter(new THREE.Vector3());
  const reference = anchors.length ? anchors : [parts.reduce((a, b) => {
    const diff = a.center.distanceToSquared(middle) - b.center.distanceToSquared(middle);
    return diff < 0 || (diff === 0 && a.id < b.id) ? a : b;
  })];

  // A seated button should lift out of the base, not slide sideways toward
  // its rim. Compare centre distances relative to the two projected widths.
  const preferred = new Map<string, { axis: Axis; sign: number }>();
  if (direction === "auto") for (const part of parts) {
    if (fixed.has(part.id)) continue;
    const base = reference.reduce((a, b) =>
      a.center.distanceToSquared(part.center) <= b.center.distanceToSquared(part.center) ? a : b);
    let best = 0;
    let axis: Axis | undefined;
    for (const k of axes) {
      const distance = Math.abs(part.center[k] - base.center[k]);
      if (distance <= tolerance) continue;
      const score = distance / Math.max(tolerance, part.size[k] + base.size[k]);
      if (score > best) { best = score; axis = k; }
    }
    if (axis) preferred.set(part.id, { axis, sign: Math.sign(part.center[axis] - base.center[axis]) });
  }

  for (const axis of axes) {
    if (direction !== "auto" && direction !== axis) continue;
    // For an explicit axis, break projection ties by the original stack
    // (largest transverse spread first), independently of mesh traversal order.
    const transverse = axes.filter(k => k !== axis);
    const centers = new THREE.Box3().setFromPoints(parts.map(p => p.center));
    const spread = centers.getSize(new THREE.Vector3());
    transverse.sort((a, b) => spread[b] - spread[a]);
    const [u, v] = transverse;
    const ordered = [...parts].sort((a, b) =>
      a.center[axis] - b.center[axis] || a.center[u] - b.center[u] || a.center[v] - b.center[v] ||
      a.size[axis] - b.size[axis] || a.size[u] - b.size[u] || a.size[v] - b.size[v]);
    const layers: { at: number; min: number; max: number; pinned: boolean; ids: string[] }[] = [];
    let previous: typeof parts[number] | undefined;
    for (const part of ordered) {
      const at = part.center[axis];
      let layer = layers.at(-1);
      const distinct = previous && (part.center.distanceTo(previous.center) > tolerance ||
        part.size.distanceTo(previous.size) > tolerance);
      if (!layer || at - layer.at > tolerance || (direction !== "auto" && distinct)) {
        layer = { at, min: Infinity, max: -Infinity, pinned: false, ids: [] };
        layers.push(layer);
      }
      previous = part;
      layer.ids.push(part.id);
      layer.pinned ||= fixed.has(part.id);
      layer.min = Math.min(layer.min, part.box.min[axis]);
      layer.max = Math.max(layer.max, part.box.max[axis]);
    }
    const gap = span * Math.min(.12, .75 / layers.length);
    const travel = [0];
    for (let i = 1; i < layers.length; i++) {
      const left = layers[i - 1], right = layers[i];
      // Only open the boundary behind a departing layer. A lateral bracket
      // should not also push a vertical pin sideways through its socket.
      const leaves = (id: string, sign: number) => {
        const move = preferred.get(id);
        return move?.axis === axis && move.sign === sign;
      };
      const opens = direction !== "auto" || left.ids.some(id => leaves(id, -1)) || right.ids.some(id => leaves(id, 1));
      const overlap = Math.max(0, left.max - right.min);
      travel.push(travel[i - 1] + (opens ? gap + overlap : 0));
    }
    // Keep the interval between fixed levels rigid. Moving anything in
    // that interval would close a gap on at least one side.
    const pinned = travel.filter((_, i) => layers[i].pinned);
    const midpoint = travel[travel.length - 1] / 2;
    const low = pinned[0] ?? midpoint;
    const high = pinned.at(-1) ?? midpoint;
    layers.forEach((layer, i) => {
      const d = travel[i] - THREE.MathUtils.clamp(travel[i], low, high);
      for (const id of layer.ids) result.get(id)![axis] = d;
    });
  }
  return result;
}

/** Plan once per assembly/axis. Seated parts must clear their sockets
 * before lateral travel, and return to their original height only once clear.
 * Sampling the same path in reverse also handles reassembly and scrubbing. */
export function explosionPath(bounds: Map<string, THREE.Box3>, direction: Axis | "auto", fixed: Set<string>) {
  const end = offsets(bounds, direction, fixed);
  const release = direction === "auto" ? null : offsets(bounds, "auto", fixed);
  let lift = 0;
  if (release && direction !== "auto") {
    const parts = [...bounds].sort((a, b) => a[1].min.x - b[1].min.x);
    for (let i = 0; i < parts.length; i++) {
      const [id, a] = parts[i];
      for (let j = i + 1; j < parts.length && parts[j][1].min.x < a.max.x; j++) {
        const [other, b] = parts[j];
        if (end.get(id)!.equals(end.get(other)!)) continue;
        if (axes.some(k => a.max[k] <= b.min[k] || b.max[k] <= a.min[k])) continue;
        let needed = Infinity;
        for (const k of axes) {
          if (k === direction) continue;
          const speed = release.get(other)![k] - release.get(id)![k];
          if (speed > 0) needed = Math.min(needed, (a.max[k] - b.min[k]) / speed);
          if (speed < 0) needed = Math.min(needed, (b.max[k] - a.min[k]) / -speed);
        }
        if (needed <= 1) lift = Math.max(lift, Math.min(1, needed * 1.05));
      }
    }
  }
  return (fraction: number) => {
    const vectors = new Map<string, THREE.Vector3>();
    const travel = lift ? THREE.MathUtils.clamp((fraction - .15) / .7, 0, 1) : fraction;
    const clearance = lift * Math.min(1, fraction / .15, (1 - fraction) / .15);
    for (const [id, delta] of end) {
      const vector = delta.clone().multiplyScalar(travel);
      if (clearance && release && direction !== "auto") {
        vector.addScaledVector(release.get(id)!, clearance);
        vector[direction] = delta[direction] * travel;
      }
      vectors.set(id, vector);
    }
    return vectors;
  };
}

export function sectionPlane(bounds: THREE.Box3, axis: Axis, fraction: number, flipped: boolean) {
  const normal = new THREE.Vector3();
  normal[axis] = flipped ? -1 : 1;
  const point = bounds.min.clone().lerp(bounds.max, fraction);
  return new THREE.Plane().setFromNormalAndCoplanarPoint(normal, point);
}

/** Rotate an axis preset, then locate the plane along its projected bounds or
 * at an explicit CAD-space point. All distances here are renderer metres. */
export function orientedSectionPlane(bounds: THREE.Box3, axis: Axis, fraction: number, flipped: boolean,
  angles: number[], pointMM?: number[] | null) {
  const normal = new THREE.Vector3();
  normal[axis] = 1;
  normal.applyEuler(new THREE.Euler(...angles.map(THREE.MathUtils.degToRad) as [number, number, number]));
  let point: THREE.Vector3;
  if (pointMM) point = new THREE.Vector3(...pointMM as [number, number, number]).multiplyScalar(.001);
  else {
    let low = Infinity, high = -Infinity;
    for (const x of [bounds.min.x, bounds.max.x]) for (const y of [bounds.min.y, bounds.max.y]) for (const z of [bounds.min.z, bounds.max.z]) {
      const projection = normal.dot(new THREE.Vector3(x, y, z));
      low = Math.min(low, projection); high = Math.max(high, projection);
    }
    point = bounds.getCenter(new THREE.Vector3());
    point.addScaledVector(normal, THREE.MathUtils.lerp(low, high, fraction) - normal.dot(point));
  }
  if (flipped) normal.negate();
  return new THREE.Plane().setFromNormalAndCoplanarPoint(normal, point);
}

type Descriptor = { key: string; pose: string };
export function classify(before?: Descriptor, after?: Descriptor) {
  if (!before) return "added";
  if (!after) return "removed";
  if (before.key !== after.key) return "uncertain";
  return before.pose !== after.pose ? "moved" : "unchanged";
}

export type Body = Descriptor & {
  id: string;
  component: string;
  name: string;
  part: PreviewPart;
  placement: THREE.Matrix4;
  bounds: THREE.Box3;
  color: THREE.Color;
  appearance?: Appearance;
  alpha: number;
  surface: boolean;
};

const toZUp = new THREE.Matrix4().makeRotationX(Math.PI / 2);

export function bodies(bytes: ArrayBuffer): Body[] {
  const {nodes, parts, missing} = parsePreview(bytes);
  if (missing.length || !nodes.length) throw new Error("Incomplete SCA preview");
  const boxes = new Map<string, THREE.Box3>();
  return nodes.map(node => {
    const part = parts.get(node.partKey)!;
    if (!boxes.has(part.key)) boxes.set(part.key, new THREE.Box3().setFromArray(part.positions));
    const placement = toZUp.clone().multiply(placementMatrix(node.transform));
    return {
      id: node.nodeId, component: componentId(node.nodeId), name: node.displayName || node.definitionId,
      key: part.key, pose: JSON.stringify(node.transform), part, placement,
      bounds: boxes.get(part.key)!.clone().applyMatrix4(placement),
      color: node.color ? new THREE.Color(...node.color) : new THREE.Color(0xd0d7df),
      appearance: node.appearance,
      alpha: node.opacity ?? 1, surface: isSurfaceNode(node.nodeId),
    };
  });
}

export function groupedBounds(items: Body[]) {
  const grouped = new Map<string, THREE.Box3>();
  for (const { component, bounds } of items) {
    if (!grouped.has(component)) grouped.set(component, new THREE.Box3());
    grouped.get(component)!.union(bounds);
  }
  return grouped;
}

export const palette: Record<string, number> = {
  added: 0x25bf80, removed: 0xe74755, common: 0xabb7c4, unchanged: 0xaebbc6,
  moved: 0x9970e5, modified: 0xf29338, uncertain: 0xe4bc32,
};
