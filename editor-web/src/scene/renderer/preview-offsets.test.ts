import * as THREE from "three";
import { expect, it, vi } from "vitest";
import { BRepRenderer } from "./brep-renderer";

it("moves the pickable node in world coordinates without accumulating offsets or modifying its placement", () => {
  const root = new THREE.Group();
  root.rotation.x = Math.PI / 2;
  const node = new THREE.Group();
  node.matrixAutoUpdate = false;
  node.matrix.makeRotationY(0.5).setPosition(1, 2, 3);
  const original = node.matrix.clone();
  root.add(node);
  root.updateMatrixWorld(true);
  const position = () => node.getWorldPosition(new THREE.Vector3());
  const start = position();
  const renderer = Object.assign(Object.create(BRepRenderer.prototype), {
    modelRoot: root, nodeObjects: new Map([["part", node]]), rebuildInstances: vi.fn(), invalidate: vi.fn(),
  });
  const apply = renderer.previewOffsets();
  const offset = new THREE.Vector3(2, -3, 4);
  apply(new Map([["part", offset]]));
  apply(new Map([["part", offset]]));
  expect(position().distanceTo(start.add(offset))).toBeLessThan(1e-10);
  apply();
  expect(node.matrix.equals(original)).toBe(true);
  expect(renderer.rebuildInstances).toHaveBeenCalledTimes(3);
});
