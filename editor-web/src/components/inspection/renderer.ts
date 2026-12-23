import { applyAppearance, surfaceUV, type Appearance } from "@/scene/appearance";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { Pose } from "@/scene/camera-rig";
import { disposeObject, edgeSegments } from "@/scene/cad-three";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { displayStyles, type DisplayStyle } from "@/scene/display-style";
import { PALETTES } from "@/scene/theme";
import { inspectionGrid } from "./grid";
import type { Body } from "./model";

export type Item = {body: Body; side: "left" | "right" | "diff"; status: string};
export type Style = { selected: boolean; tinted: boolean; visible: boolean; alpha: number; color: THREE.Color; offset?: THREE.Vector3; transform?: THREE.Matrix4; appearance?: Appearance };

/** Separate, on-demand WebGL pass for the read-only views. The editor uses WebGPU
 * node materials. Inspection needs a stencil buffer without changing the editor. */
export function createPane(canvas: HTMLCanvasElement, items: Item[], changed: (pose: Pose) => void, pick: (id: string) => void, source?: THREE.PerspectiveCamera) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.localClippingEnabled = true;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(source?.fov ?? 36, 1, .0001, 100);
  camera.up.set(0, 0, 1);
  camera.position.set(1, -1, .8);
  if (source) camera.up.copy(source.up);
  const controls = new OrbitControls(camera, canvas);
  controls.zoomToCursor = true;
  const key = new THREE.DirectionalLight(0xffffff, 2.1);
  key.position.set(2, -3, 5);
  const rim = new THREE.DirectionalLight(0xc4dcff, 1.3);
  rim.position.set(-3, 2, 1);
  scene.add(new THREE.HemisphereLight(0xffffff, 0xa9b5c1, 1.7), key, rim);
  const plane = new THREE.Plane();
  const planes = [plane];
  const cut = new THREE.Vector4();
  const z = new THREE.Vector3(0, 0, 1);
  const model = new THREE.Group();
  const grid = inspectionGrid();
  grid.visible = false;
  scene.add(model, grid);
  const palette = () => PALETTES[document.documentElement.classList.contains("dark") ? "dark" : "light"];
  function build(items: Item[]) {
    const instances = new Map<Body["part"], {face: THREE.BufferGeometry; edge: LineSegmentsGeometry}>();
    return items.map((item, index) => {
      const { body } = item;
      const { part } = body;
      if (!instances.has(part)) {
        const face = new THREE.BufferGeometry();
        face.setAttribute("position", new THREE.BufferAttribute(part.positions, 3));
        face.setAttribute("normal", new THREE.BufferAttribute(part.normals, 3));
        face.setIndex(new THREE.BufferAttribute(part.indices, 1));
        surfaceUV(face);
        const edge = new LineSegmentsGeometry();
        const points = edgeSegments(part);
        if (points.length) edge.setPositions(points);
        instances.set(part, { face, edge });
      }
      const {face, edge} = instances.get(part)!;
      const surface = new THREE.MeshStandardMaterial({
        roughness: .64, metalness: .07, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
      });
      // Analytic section outline, in pixel units regardless of zoom.
      surface.onBeforeCompile = shader => {
        shader.uniforms.uSection = {value: cut};
        shader.vertexShader = "varying vec3 inspectPosition;\n" + shader.vertexShader.replace(
          "#include <begin_vertex>", "#include <begin_vertex>\ninspectPosition=(modelMatrix*vec4(position,1.)).xyz;");
        shader.fragmentShader = "uniform vec4 uSection; varying vec3 inspectPosition;\n" + shader.fragmentShader.replace(
          "#include <opaque_fragment>", "float cutDist = abs(dot(uSection,vec4(inspectPosition,1.)));\n" +
          "if(cutDist < 1.65*fwidth(cutDist)) outgoingLight=vec3(.7,.115,.01);\n#include <opaque_fragment>");
      };
      const mesh = new THREE.Mesh(face, surface);
      mesh.userData.id = body.id;
      const edges = new LineSegments2(edge, new LineMaterial({
        polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, depthWrite: false,
      }));
      const group = new THREE.Group();
      group.matrixAutoUpdate = false;
      group.add(mesh, edges);
      model.add(group);

      // Each closed body writes and consumes its own winding count, so a hole in one
      // part cannot erase another part's section. Only the kept half enters the stencil.
      const stencil = new THREE.Object3D();
      group.add(stencil);
      for (const back of [true, false]) {
        const op = back ? THREE.IncrementWrapStencilOp : THREE.DecrementWrapStencilOp;
        const mask = new THREE.Mesh(face, new THREE.MeshBasicMaterial({
          side: back ? THREE.BackSide : THREE.FrontSide, depthWrite: false, depthTest: false, colorWrite: false,
          stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, stencilZPass: op, clippingPlanes: planes,
        }));
        mask.renderOrder = index * 3 + (back ? 0 : 1);
        stencil.add(mask);
      }
      const cap = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshBasicMaterial({
        color: 0xffb864, side: THREE.DoubleSide, stencilWrite: true, stencilRef: 0, stencilFunc: THREE.NotEqualStencilFunc,
        stencilFail: THREE.ZeroStencilOp, stencilZFail: THREE.ZeroStencilOp, stencilZPass: THREE.ZeroStencilOp,
      }));
      cap.renderOrder = index * 3 + 2;
      cap.frustumCulled = false;
      cap.onAfterRender = () => renderer.clearStencil();
      model.add(cap);
      mesh.renderOrder = items.length * 3;
      edges.renderOrder = mesh.renderOrder + 1;
      return { item, group, surface, mesh, edges, stencil, cap };
    });
  }
  let entries = build(items);

  let raf = 0;
  let updating = false;
  let clipping = false;
  let radius = 1;

  function invalidate() {
    if (raf) return;
    raf = requestAnimationFrame(() => {
      raf = 0;
      const distance = camera.position.distanceTo(controls.target);
      camera.near = Math.max(1e-7, Math.min(distance, radius) * .001);
      camera.far = distance + 30 * radius;
      camera.updateProjectionMatrix();
      if (grid.visible) grid.update(controls.target, distance, palette());
      renderer.render(scene, camera);
    });
  }
  function pose(): Pose {
    return {position: camera.position.clone(), target: controls.target.clone(), up: camera.up.clone()};
  }
  function apply(p: Pose) {
    updating = true;
    camera.position.copy(p.position);
    camera.up.copy(p.up);
    controls.target.copy(p.target);
    controls.update();
    updating = false;
    invalidate();
  }
  controls.addEventListener("change", () => {
    invalidate();
    if (!updating) changed(pose());
  });
  function resize() {
    const {clientWidth: width, clientHeight: height} = canvas;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    invalidate();
  }
  const themeObserver = new MutationObserver(() => {
    for (const {edges} of entries) {
      const role = edges.userData.themeColor as "selection" | "edge" | undefined;
      if (role) edges.material.color.set(palette()[role]);
    }
    invalidate();
  });
  themeObserver.observe(document.documentElement, {attributes: true, attributeFilter: ["class"]});
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  resize();

  const start = new THREE.Vector2();
  const ray = new THREE.Raycaster();
  function down(e: PointerEvent) { start.set(e.clientX, e.clientY); }
  function up(e: PointerEvent) {
    if (e.button !== 0 || Math.hypot(e.clientX - start.x, e.clientY - start.y) > 4) return;
    const rect = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((e.clientX - rect.left) / rect.width * 2 - 1, 1 - (e.clientY - rect.top) / rect.height * 2), camera);
    const hits = ray.intersectObjects(entries.filter(e => e.group.visible && e.item.side !== "diff").map(e => e.mesh), false);
    const hit = hits.find(h => !clipping || plane.distanceToPoint(h.point) >= 0);
    pick(hit?.object.userData.id ?? "");
  }
  canvas.addEventListener("pointerdown", down);
  canvas.addEventListener("pointerup", up);
  return {
    pose, apply,
    setGrid(visible: boolean) { grid.visible = visible; invalidate(); },
    // Keep the WebGL context, lights and controls when browsing history.
    replace(next: Item[]) {
      disposeObject(model);
      model.clear();
      entries = build(next);
      invalidate();
    },
    fit(bounds: THREE.Box3) {
      resize();
      const target = bounds.getCenter(new THREE.Vector3());
      radius = Math.max(bounds.getSize(new THREE.Vector3()).length() / 2, .00001);
      const distance = radius / Math.sin(Math.atan(Math.tan(camera.fov * Math.PI / 360) * Math.min(camera.aspect, 1)));
      controls.minDistance = radius * .01;
      controls.maxDistance = distance * 30;
      apply({target, up: z, position: target.clone().addScaledVector(new THREE.Vector3(1, -1.4, .9).normalize(), distance * 1.08)});
    },
    update(style: (item: Item) => Style, section: THREE.Plane | null, display: DisplayStyle) {
      const mode = displayStyles[display];
      const theme = palette();
      clipping = !!section;
      if (section) {
        plane.copy(section);
        cut.set(plane.normal.x, plane.normal.y, plane.normal.z, plane.constant);
      } else cut.set(0,0,0,1);
      for (const {item, group, surface, edges, stencil, cap} of entries) {
        const {visible, color, alpha, offset, transform, appearance, selected, tinted} = style(item);
        const body = item.body;
        group.visible = visible;
        cap.visible = stencil.visible = mode.faces && visible && clipping && !body.surface;
        if (!visible) continue;
        group.matrix.copy(body.placement);
        if (transform) group.matrix.premultiply(transform);
        if (offset) group.matrix.setPosition(new THREE.Vector3().setFromMatrixPosition(group.matrix).add(offset));
        group.matrixWorldNeedsUpdate = true;
        applyAppearance(surface, appearance);
        surface.color.copy(color);
        surface.visible = mode.faces;
        edges.visible = !!edges.geometry.attributes.instanceStart && (mode.width > 0 || selected);
        edges.material.linewidth = selected ? 2.4 : mode.width;
        const role = selected ? "selection" : !mode.faces && tinted ? undefined : "edge";
        edges.userData.themeColor = role;
        if (role) edges.material.color.set(theme[role]);
        else edges.material.color.copy(color);
        for (const mat of [surface, edges.material]) {
          const transparent = alpha < 1;
          if (mat.transparent !== transparent || !!mat.clippingPlanes !== clipping) mat.needsUpdate = true;
          mat.clippingPlanes = clipping ? planes : null;
          mat.transparent = transparent;
          mat.depthWrite = mat === surface && !transparent;
          mat.opacity = alpha;
        }
        if (cap.visible) {
          const center = body.bounds.getCenter(new THREE.Vector3());
          if (transform) center.applyMatrix4(transform);
          if (offset) center.add(offset);
          plane.projectPoint(center, cap.position);
          cap.quaternion.setFromUnitVectors(z, plane.normal);
          cap.scale.setScalar(body.bounds.getSize(new THREE.Vector3()).length() * 1.05);
        }
      }
      invalidate();
    },
    dispose() {
      themeObserver.disconnect();
      observer.disconnect();
      canvas.removeEventListener("pointerdown", down);
      canvas.removeEventListener("pointerup", up);
      controls.dispose();
      cancelAnimationFrame(raf);
      disposeObject(scene);
      renderer.dispose();
    },
  };
}
