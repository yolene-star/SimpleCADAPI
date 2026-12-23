import { it, expect } from "vitest";
import * as THREE from "three";
import { orientedSectionPlane } from "./model";
import { distinguishColors } from "./distinguish";
import { applyAppearance, finishTexture, surfaceUV } from "@/scene/appearance";

it("places a rotated section at an explicit CAD point and flips the kept side", () => {
  const bounds = new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1,2,3));
  const plane = orientedSectionPlane(bounds, "z", .5, false, [0,90,0], [120,0,0]);
  expect(plane.normal.x).toBeCloseTo(1);
  expect(plane.distanceToPoint(new THREE.Vector3(.12,0,0))).toBeCloseTo(0);
  const flipped = orientedSectionPlane(bounds, "z", .5, true, [0,90,0], [120,0,0]);
  expect(plane.distanceToPoint(new THREE.Vector3(.2,0,0))).toBeCloseTo(-flipped.distanceToPoint(new THREE.Vector3(.2,0,0)));
});

it("slides along projected bounds when the section is oblique", () => {
  const bounds = new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1,1,1));
  const plane = orientedSectionPlane(bounds, "z", 0, false, [0,45,0]);
  expect(plane.distanceToPoint(new THREE.Vector3())).toBeCloseTo(0);
});

it("gives repeated/overlapping part instances deterministic distinct colours", () => {
  const box = new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1,1,1));
  const items = ["bolt1", "bolt2", "bolt3", "rail"].map(id => ({id, bounds: box}));
  const before = distinguishColors(items), after = distinguishColors([...items].reverse());
  expect(new Set([...before.values()].map(c => c.getHexString())).size).toBe(4);
  for (const [id, color] of before) expect(color.equals(after.get(id)!)).toBe(true);
});

it("builds repeatable texture maps, maps all faces and disposes replaced textures", () => {
  const a = finishTexture("wood", 8), b = finishTexture("wood", 8);
  expect(a.image.data).toEqual(b.image.data);
  expect(a.repeat.x).toBe(.125);
  const geometry = new THREE.BoxGeometry(.01,.02,.03); geometry.deleteAttribute("uv"); surfaceUV(geometry);
  expect(geometry.getAttribute("uv").count).toBe(geometry.getAttribute("position").count);
  const material = new THREE.MeshStandardMaterial();
  applyAppearance(material, {finish: "brushed", roughness: .2, metalness: .9, texture_scale: 10, bump: .1});
  const old = material.map!;
  let disposed = false; old.addEventListener("dispose", () => {disposed = true;});
  applyAppearance(material, {finish: "plain", roughness: .6, metalness: .1, texture_scale: 10, bump: 0});
  expect(disposed).toBe(true); expect(material.map).toBeNull(); expect(material.roughness).toBe(.6);
  material.dispose(); geometry.dispose(); a.dispose(); b.dispose();
});
