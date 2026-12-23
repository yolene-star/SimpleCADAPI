import * as THREE from "three";
import { GRID_LOD_PX, GRID_REACH, GRID_SCALE } from "@/scene/grid-settings";
import type { ScenePalette } from "@/scene/theme";

/** WebGL counterpart of GroundGrid for the stencil inspection pass. */
export function inspectionGrid() {
  const uniforms = {
    ink: {value: new THREE.Color()},
    opacityRange: {value: new THREE.Vector2()},
    scale: {value: GRID_SCALE},
    transition: {value: GRID_LOD_PX},
  };
  const material = new THREE.ShaderMaterial({
    uniforms, transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
    vertexShader: `
      varying vec2 p, local;
      void main() {
        local = position.xy;
        vec4 world = modelMatrix * vec4(position,1.);
        p = world.xy;
        gl_Position = projectionMatrix * viewMatrix * world;
      }`,
    fragmentShader: `
      varying vec2 p, local;
      uniform vec3 ink;
      uniform vec2 opacityRange;
      uniform float scale, transition;
      float lines(float stepSize, float width, vec2 pixel) {
        vec2 d = abs(fract(p / stepSize - .5) - .5) * stepSize / pixel;
        return 1. - smoothstep(.5*width-.5, .5*width+.5, min(d.x,d.y));
      }
      void main() {
        vec2 pixel = max(fwidth(p),vec2(1e-9));
        float lod = log(max(pixel.x,pixel.y)*transition)/log(10.);
        float blend = fract(lod), fine = pow(10.,floor(lod))*scale;
        float alpha = max(lines(fine,1.,pixel)*smoothstep(1.5,3.,fine/max(pixel.x,pixel.y))*opacityRange.x*(1.-blend),
                          lines(fine*10.,1.25,pixel)*mix(opacityRange.y,opacityRange.x,blend));
        alpha = max(alpha,lines(fine*100.,1.25,pixel)*opacityRange.y*blend);
        gl_FragColor = vec4(ink,alpha*(1.-smoothstep(.45,1.,length(local))));
        #include <colorspace_fragment>
      }`,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2,2), material);
  mesh.renderOrder = -2;
  return Object.assign(mesh, {
    update(target: THREE.Vector3, distance: number, palette: ScenePalette) {
      mesh.position.set(target.x, target.y, 0);
      mesh.scale.setScalar(distance * GRID_REACH);
      uniforms.ink.value.set(palette.grid);
      // This pass blends directly into the canvas without ACES tone mapping.
      const gain = palette.clearBoost > 1 ? .14 : .45;
      uniforms.opacityRange.value.set(palette.gridMinorAlpha, palette.gridMajorAlpha).multiplyScalar(gain);
    },
  });
}
