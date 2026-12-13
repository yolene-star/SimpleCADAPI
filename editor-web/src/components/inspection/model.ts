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
    const ordered = [...parts].sort((a, b) => a.center[axis] - b.center[axis]);
    const layers: { at: number; min: number; max: number; pinned: boolean; ids: string[] }[] = [];
    for (const part of ordered) {
      const at = part.center[axis];
      let layer = layers.at(-1);
      if (!layer || at - layer.at > tolerance) {
        layer = { at, min: Infinity, max: -Infinity, pinned: false, ids: [] };
        layers.push(layer);
      }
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

export function sectionPlane(bounds: THREE.Box3, axis: Axis, fraction: number, flipped: boolean) {
  const normal = new THREE.Vector3();
  normal[axis] = flipped ? -1 : 1;
  const point = bounds.min.clone().lerp(bounds.max, fraction);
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
