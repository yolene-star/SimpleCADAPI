import * as THREE from "three";
import { parsePreview, isSurfaceNode, type PreviewPart } from "@/lib/preview";
import { placementMatrix } from "@/scene/cad-three";

export type Axis = "x" | "y" | "z";
export type Snapshot = { id: string; name: string; bytes: ArrayBuffer; ground?: string[]; explode?: Record<string, number[]> };

export function componentId(node: string) {
  return node.split("/")[2] || node;
}

export function offsets(bounds: Map<string, THREE.Box3>, direction: Axis | "auto", fixed: Set<string>, saved?: Record<string, number[]>) {
  const box = new THREE.Box3();
  bounds.forEach(b => box.union(b));
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3()).length();
  const results = new Map<string, THREE.Vector3>();
  for (const [id, part] of bounds) {
    // SCA uses one assembly diagonal along the normalised centre displacement.
    // A component on the centre plane does not move in that axis mode.
    const delta = part.getCenter(new THREE.Vector3()).sub(center);
    const model = saved?.[id];
    if (fixed.has(id)) delta.setScalar(0);
    else if (direction === "auto" && Array.isArray(model) && model.length === 3 && model.every(Number.isFinite))
      delta.fromArray(model).multiplyScalar(.001);
    else if (direction === "auto") delta.normalize().multiplyScalar(size);
    else {
      const d = delta[direction];
      delta.setScalar(0);
      if (Math.abs(d) > size * 1e-9) delta[direction] = Math.sign(d) * size;
    }
    results.set(id, delta);
  }
  return results;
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
