import * as THREE from "three";

export type Appearance = {
  finish: "plain" | "brushed" | "wood" | "grain" | "checker";
  roughness: number; metalness: number; texture_scale: number; bump: number;
  color?: [number, number, number];
};

/** Local planar UVs in millimetres. Dominant face normals keep the texture
 * visible on every side; instances of the same part share the same mapping. */
export function surfaceUV(geometry: THREE.BufferGeometry) {
  if (geometry.hasAttribute("uv")) return;
  const positions = geometry.getAttribute("position"), normals = geometry.getAttribute("normal");
  if (!positions || !normals) return;
  const uv = new Float32Array(positions.count * 2);
  for (let i = 0; i < positions.count; i++) {
    const nx = Math.abs(normals.getX(i)), ny = Math.abs(normals.getY(i)), nz = Math.abs(normals.getZ(i));
    const x = positions.getX(i), y = positions.getY(i), z = positions.getZ(i);
    uv[i * 2] = (nx >= ny && nx >= nz ? z : x) * 1000;
    uv[i * 2 + 1] = (ny >= nx && ny >= nz ? z : y) * 1000;
  }
  geometry.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
}

/** Reproducible texture tiles: no remote resources or browser canvas required. */
export function finishTexture(finish: Appearance["finish"], tileMM: number) {
  const size = 128, data = new Uint8Array(size * size * 4);
  let seed = 234567;
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const noise = seed / 4294967296;
    const value = finish === "wood" ? .68 + .2 * Math.sin(y * .36 + 2 * Math.sin(x * .048)) + .05 * noise
      : finish === "brushed" ? .76 + .14 * Math.sin(y * 2.8) + .06 * noise
      : finish === "checker" ? ((x < 64) === (y < 64) ? .96 : .48)
      : .7 + .28 * noise;
    const at = (y * size + x) * 4;
    data[at] = data[at + 1] = data[at + 2] = Math.round(value * 255);
    data[at + 3] = 255;
  }
  const texture = new THREE.DataTexture(data, size, size);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.setScalar(1 / Math.max(.01, tileMM));
  texture.magFilter = THREE.LinearFilter;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

type Surface = THREE.Material & {
  color: THREE.Color; roughness: number; metalness: number;
  map: THREE.Texture | null; bumpMap: THREE.Texture | null; bumpScale: number;
};
const states = new WeakMap<THREE.Material, {appearance?: Appearance; texture?: THREE.Texture}>();
export function applyAppearance(material: Surface, appearance?: Appearance) {
  const previous = states.get(material);
  if (previous && previous.appearance === appearance) return;
  previous?.texture?.dispose();
  material.map = material.bumpMap = null;
  material.roughness = appearance?.roughness ?? .52;
  material.metalness = appearance?.metalness ?? .08;
  if (appearance?.color) material.color.setRGB(...appearance.color);
  let texture: THREE.Texture | undefined;
  if (appearance && appearance.finish !== "plain") {
    texture = finishTexture(appearance.finish, appearance.texture_scale);
    material.map = material.bumpMap = texture;
    material.bumpScale = appearance.bump * .0003;
  }
  states.set(material, {appearance, texture});
  material.userData.appearance = appearance;
  if (!material.userData.finishDisposal) {
    material.addEventListener("dispose", () => states.get(material)?.texture?.dispose());
    material.userData.finishDisposal = true;
  }
  material.needsUpdate = true;
}
