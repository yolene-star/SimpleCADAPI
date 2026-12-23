import * as THREE from "three";
import type { Body } from "./model";

/** Greedily separate colours of nearby/overlapping bounding boxes. Each
 * instance is a vertex, even when it reuses the same part definition. */
export function distinguishColors(bodies: Pick<Body, "id" | "bounds">[]) {
  const colors = new Map<string, THREE.Color>();
  const envelope = new THREE.Box3();
  bodies.forEach(b => envelope.union(b.bounds));
  const span = Math.max(1e-6, envelope.getSize(new THREE.Vector3()).length());
  const distance = (a: THREE.Box3, b: THREE.Box3) => Math.hypot(...(["x", "y", "z"] as const).map(k => Math.max(0, a.min[k] - b.max[k], b.min[k] - a.max[k])));
  const ordered = [...bodies].sort((a, b) => a.id.localeCompare(b.id));
  const candidates = Array.from({length: Math.max(24, bodies.length * 2)}, (_, i) =>
    new THREE.Color().setHSL((i * .61803398875) % 1, .62 + (i % 2) * .1, .48 + (i % 3) * .08));
  const used = new Set<number>();
  for (const body of ordered) {
    const neighbours = ordered.filter(other => colors.has(other.id)).map(other => ({
      color: colors.get(other.id)!, weight: 1 + 8 * distance(body.bounds, other.bounds) / span,
    })).sort((a,b) => a.weight - b.weight).slice(0,12);
    let best = 0, score = -Infinity;
    candidates.forEach((color, i) => {
      if (used.has(i)) return;
      let separation = Infinity;
      for (const other of neighbours) {
        const delta = Math.hypot(color.r - other.color.r, color.g - other.color.g, color.b - other.color.b);
        separation = Math.min(separation, delta * other.weight);
      }
      if (separation > score) { score = separation; best = i; }
    });
    used.add(best);
    colors.set(body.id, candidates[best]);
  }
  return colors;
}
