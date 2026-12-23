import { parsePreview } from "@/lib/preview";
import { distinguishColors } from "./distinguish";
import { MotionControls } from "./MotionControls";
import { motionMatrix, motionIssue } from "./motion";
import { Numeric, VectorFields } from "./controls";
import { projectFetch } from "@/lib/project";
import { getDisplayStyle, subscribeDisplayStyle } from "@/scene/display-style";
import { ModelControls, StylePicker } from "../ModelControls";
import type { SceneView } from "@/scene/scene-view";
import { useSyncExternalStore, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ArrowLeftRight, Box, Columns2, Eye, EyeOff, Focus, Layers, Link2, Maximize, Pin, RotateCcw, SlidersHorizontal, X } from "lucide-react";
import * as THREE from "three";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { bodies, classify, groupedBounds, explosionPath, palette, orientedSectionPlane, type Axis, type Body, type Snapshot } from "./model";
import { createPane, type Item } from "./renderer";

type Props = {
  view?: React.RefObject<SceneView | null>;
  initiallyExploded?: boolean;
  toolsOpen?: boolean;
  onHideTools?: () => void;
  left: Snapshot;
  right?: Snapshot;
  onClose: () => void;
  details?: ReactNode;
  geometry?: { added?: ArrayBuffer; removed?: ArrayBuffer; common?: ArrayBuffer };
  parts?: {id: string; status: string}[];
};

type Pane = ReturnType<typeof createPane>;
const axes: Axis[] = ["x", "y", "z"];

function toggle(current: Set<string>, id: string) {
  const next = new Set(current);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

function useGround(snapshot?: Snapshot) {
  const [meta, setMeta] = useState<Pick<Snapshot, "ground">>();
  const id = snapshot?.id;
  const known = snapshot?.ground;
  useEffect(() => {
    setMeta(undefined);
    if (!id || known) return;
    const controller = new AbortController();
    // Unchecked previews can still explode locally using assembly bounds.
    void projectFetch("/api/inspection/explode", {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({ id }), signal: controller.signal,
    }).then(async result => {
      if (!result.ok) return;
      const payload = await result.json();
      if (!controller.signal.aborted) setMeta(payload);
    }).catch(() => {});
    return () => controller.abort();
  }, [id, known]);
  return known ?? meta?.ground;
}

function range(label: string, value: number, change: (n: number) => void, min = 0, readout = value + "%") {
  return <label className="grid flex-1 gap-1.5">
    <span className="flex items-center justify-between gap-2">{label}<output className="text-name tabular-nums">{readout}</output></span>
    <input aria-label={label} className="w-full accent-primary" type="range" min={min} max={100} value={value} onChange={e => change(e.target.valueAsNumber)} />
  </label>;
}

function parse(left: ArrayBuffer, right?: ArrayBuffer, geometry?: Props["geometry"]) {
  const a = bodies(left);
  const b = right ? bodies(right) : [];
  const diff: Item[] = [];
  if (geometry) {
    for (const [status, bytes] of Object.entries(geometry)) {
      if (bytes) for (const body of bodies(bytes)) diff.push({body, status, side: "diff"});
    }
  }
  const all = new Map<string, Body>();
  const bounds = new THREE.Box3();
  for (const item of [...a, ...b]) {
    all.set(item.id, item);
    bounds.union(item.bounds);
  }
  return {a, b, diff, all, bounds, groupsA: groupedBounds(a), groupsB: groupedBounds(b)};
}

export function InspectionView({ view, toolsOpen, onHideTools, initiallyExploded, left, right, onClose, details, geometry, parts }: Props) {
  const { t } = useI18n();
  const first = useRef<HTMLCanvasElement>(null);
  const second = useRef<HTMLCanvasElement>(null);
  const panes = useRef<Pane[]>([]);
  const display = useSyncExternalStore(subscribeDisplayStyle, getDisplayStyle);
  const [localTools, setTools] = useState(window.innerWidth > 820);
  const tools = toolsOpen ?? localTools;
  const [synced, setSynced] = useState(true);
  const sync = useRef(true);
  const [swap, setSwap] = useState(false);
  const [overlay, setOverlay] = useState(false);
  const [highlight, setHighlight] = useState(true);
  const [selected, setSelected] = useState("");
  const [hidden, setHidden] = useState(new Set<string>());
  const [pinned, setPinned] = useState(new Set<string>());
  const [opacity, setOpacity] = useState(100);
  const [distinguish, setDistinguish] = useState(false);
  const [angles, setAngles] = useState<[number, number, number]>([0, 0, 0]);
  const [sectionPoint, setSectionPoint] = useState<[number, number, number] | null>(null);
  const [spreadScale, setSpreadScale] = useState<[number, number, number]>([1, 1, 1]);
  const [componentOffsets, setComponentOffsets] = useState<Record<string, [number, number, number]>>({});
  const [jointValues, setJointValues] = useState<Record<string, number>>({});
  const [local, setLocal] = useState<Record<string, number>>({});
  const [direction, setDirection] = useState<Axis | "auto">("auto");
  const [factor, setFactor] = useState(initiallyExploded ? 100 : 0);
  const [section, setSection] = useState<Axis | null>(null);
  const [fraction, setFraction] = useState(50);
  const [flipped, setFlipped] = useState(false);
  const [error, setError] = useState("");
  const animation = useRef(0);
  const leftMeta = useGround(left);
  const rightMeta = useGround(right);
  const data = useMemo(() => {
    try { return parse(left.bytes, right?.bytes, geometry); }
    catch { return null; }
  }, [left.bytes, right?.bytes, geometry]);
  const scene = useMemo(() => {
    if (!data) return null;
    const mapA = new Map(data.a.map(b => [b.id, b]));
    const mapB = new Map(data.b.map(b => [b.id, b]));
    const statuses = new Map(parts?.map(p => [p.id, p.status]));
    const convert = (items: Body[], side: "left" | "right"): Item[] => items.map(body => ({
      body, side, status: statuses.get(body.id) ?? classify(mapA.get(body.id), mapB.get(body.id)),
    }));
    const leftItems = convert(data.a, "left");
    const rightItems = convert(data.b, "right");
    return { leftItems, rightItems, statuses: new Set([...leftItems, ...rightItems].map(i => i.status)) };
  }, [data, parts]);

  const motion = useMemo(() => {
    try { return parsePreview(left.bytes).motion; } catch { return undefined; }
  }, [left.bytes]);
  const motionError = useMemo(() => motion && data ? motionIssue(motion, data.a.map(b => b.id)) : "", [motion, data]);
  const colors = useMemo(() => data ? distinguishColors([...data.all.values()]) : new Map<string, THREE.Color>(), [data]);
  const transforms = useMemo(() => {
    const out = new Map<string, THREE.Matrix4>();
    if (motion && !motionError && data && !right) for (const b of data.a) out.set(b.id, motionMatrix(b.id, motion, jointValues));
    return out;
  }, [motion, motionError, data, right, jointValues]);
  const motionActive = !!motion && !motionError && Object.keys(jointValues).length > 0;

  const ground = useMemo(() => {
    const fixed = new Set([...(leftMeta ?? []), ...(rightMeta ?? [])]);
    if (data && fixed.size === 0)
      for (const key of data.groupsA.keys()) if (/^(?:ground|base|底座|基座)$/i.test(key)) fixed.add(key);
    return fixed;
  }, [data, leftMeta, rightMeta]);
  const paths = useMemo(() => {
    if (!data) return null;
    const fixed = new Set([...ground, ...pinned]);
    return {
      left: explosionPath(data.groupsA, direction, fixed),
      right: explosionPath(data.groupsB, direction, fixed),
    };
  }, [data, direction, ground, pinned]);

  const displacements = useMemo(() => {
    if (!paths) return null;
    const result = {left: paths.left(factor / 100), right: paths.right(factor / 100)};
    for (const side of [result.left, result.right]) for (const [id, offset] of side) {
      offset.multiply(new THREE.Vector3(...spreadScale));
      if (!ground.has(id) && !pinned.has(id) && componentOffsets[id]) offset.add(new THREE.Vector3(...componentOffsets[id]).multiplyScalar(.001));
    }
    return result;
  }, [paths, factor, spreadScale, componentOffsets, ground, pinned]);

  const visibleBounds = useMemo(() => {
    const box = new THREE.Box3();
    if (scene && displacements) {
      for (const {body, side} of [...scene.leftItems, ...scene.rightItems]) {
        if (hidden.has(body.id) || side === "diff") continue;
        const offset = displacements[side].get(body.component)!;
        const bounds = body.bounds.clone();
        const transform = transforms.get(body.id);
        if (transform) bounds.applyMatrix4(transform);
        box.union(bounds.translate(offset));
      }
    }
    return box.isEmpty() ? data?.bounds ?? box : box;
  }, [scene, data, hidden, displacements, transforms]);

  // Frame the actual translated assembly, including an off-centre fixed base.
  const framing = useMemo(() => {
    if (!data || !displacements) return null;
    const box = new THREE.Box3();
    for (const [groups, vectors] of [[data.groupsA, displacements.left], [data.groupsB, displacements.right]] as const) {
      for (const [id, bounds] of groups) box.union(bounds.clone().translate(vectors.get(id)!));
    }
    return box;
  }, [data, displacements]);
  // Keep the interactive editor visible until an effect needs the stencil renderer.
  const effects = !view || !!(distinguish || motionActive || Object.keys(componentOffsets).length || section || selected || hidden.size || opacity !== 100
    || Object.values(local).some(value => value !== 100));
  useEffect(() => {
    if (view && !tools && !effects && !factor) onClose();
  }, [view, tools, effects, factor, onClose]);
  // Exploding alone keeps the editor camera, grid, picking and gizmo live.
  const live = useRef<((offsets?: Map<string, THREE.Vector3>, bounds?: THREE.Box3) => void) | null>(null);
  const exploded = factor > 0;
  useLayoutEffect(() => {
    const engine = view?.current?.engine;
    if (!engine || effects || !data || !exploded) return;
    const translate = engine.previewOffsets();
    let before = data.bounds;
    live.current = (offsets, after = data.bounds) => {
      translate(offsets);
      const { camera, controls } = engine;
      const diameter = (box: THREE.Box3) => Math.max(1e-6, box.getSize(new THREE.Vector3()).length());
      const delta = after.getCenter(new THREE.Vector3()).sub(before.getCenter(new THREE.Vector3()));
      camera.position.sub(controls.target).multiplyScalar(diameter(after) / diameter(before));
      controls.target.add(delta);
      camera.position.add(controls.target);
      controls.update();
      before = after;
    };
    return () => {
      live.current?.();
      live.current = null;
    };
  }, [view, effects, data, exploded]);
  useLayoutEffect(() => {
    if (!live.current || !data || !displacements || !framing) return;
    live.current(new Map(data.a.map(b => [b.id, displacements.left.get(b.component)!])), framing);
  }, [data, displacements, framing, effects, view]);

  const previousFrame = useRef<THREE.Box3 | null>(null);
  useLayoutEffect(() => {
    return () => cancelAnimationFrame(animation.current);
  }, []);
  useLayoutEffect(() => {
    if (!effects || !data || !scene || !first.current) return;
    const engine = view?.current?.engine;
    const create = (canvas: HTMLCanvasElement, items: Item[], other: number) => {
      panes.current.push(createPane(canvas, items, pose => {
        if (sync.current) panes.current[other]?.apply(pose);
      }, setSelected, engine?.camera));
    };
    try {
      const primary = overlay ? [...scene.leftItems, ...scene.rightItems, ...data.diff] : scene.leftItems;
      create(first.current, primary, 1);
      if (second.current) create(second.current, scene.rightItems, 0);
      panes.current.forEach(p => p.fit(data.bounds));
      if (engine) panes.current[0].setGrid(engine.groundVisible);
      if (engine) panes.current[0].apply({
        position: engine.camera.position, target: engine.controls.target, up: engine.camera.up,
      });
      previousFrame.current = data.bounds;
      setError("");
    } catch (e) {
      setError(String(e));
    }
    return () => {
      panes.current.forEach(p => p.dispose());
      panes.current = [];
      previousFrame.current = null;
    };
  }, [data, scene, overlay, effects, view]);
  const useDiff = !!(overlay && highlight && data?.diff.length);
  useLayoutEffect(() => {
    if (!data || !displacements) return;
    const plane = section ? orientedSectionPlane(visibleBounds, section, fraction / 100, flipped, angles, sectionPoint) : null;
    const selectedColor = new THREE.Color(0x2388eb);
    for (const pane of panes.current) pane.update(({body, side, status}) => {
      const diff = side === "diff";
      const marked = right && highlight;
      const tint = marked ? palette[status] : undefined;
      let alpha = (local[body.id] ?? opacity) * body.alpha / 100;
      if (overlay && !diff) alpha *= side === "left" ? .4 : .78;
      if (diff && status === "common") alpha *= .48;
      if (diff && status === "removed") alpha *= .68;
      return {
        visible: diff ? useDiff : !useDiff && !hidden.has(body.id) && !(overlay && side === "left" && status === "unchanged"),
        color: !diff && body.id === selected ? selectedColor : tint ? new THREE.Color(tint) : distinguish ? colors.get(body.id)! : body.appearance?.color ? new THREE.Color(...body.appearance.color) : body.color,
        selected: !diff && body.id === selected,
        tinted: !!tint || distinguish,
        appearance: body.appearance,
        transform: transforms.get(body.id),
        alpha,
        offset: diff ? undefined : displacements[side].get(body.component)!,
      };
    }, plane, display);
  }, [data, scene, visibleBounds, displacements, overlay, highlight, useDiff, selected, hidden, section, fraction, flipped, right, local, opacity, angles, sectionPoint, distinguish, colors, transforms, display]);
  useLayoutEffect(() => {
    const before = previousFrame.current;
    const after = useDiff ? data?.bounds : framing;
    if (!before || !after) return;
    const delta = after.getCenter(new THREE.Vector3()).sub(before.getCenter(new THREE.Vector3()));
    const diameter = (box: THREE.Box3) => Math.max(1e-6, box.getSize(new THREE.Vector3()).length());
    const ratio = diameter(after) / diameter(before);
    for (const pane of panes.current) {
      const pose = pane.pose();
      pose.position.sub(pose.target).multiplyScalar(ratio);
      pose.target.add(delta);
      pose.position.add(pose.target);
      pane.apply(pose);
    }
    previousFrame.current = after;
  }, [data, framing, overlay, useDiff, effects]);

  const animate = () => {
    cancelAnimationFrame(animation.current);
    const target = factor > 0 ? 0 : 100;
    const start = performance.now();
    function tick(now: number) {
      const u = Math.min(1, Math.max(0, now - start) / 540);
      setFactor(Math.round(factor + (target - factor) * (3 - 2 * u) * u * u));
      if (u < 1) animation.current = requestAnimationFrame(tick);
    }
    animation.current = requestAnimationFrame(tick);
  };

  const labels: Record<string, string> = {
    added:t("Added"), removed:t("Removed"), moved:t("Moved"), modified:t("Modified geometry"),
    uncertain:t("Uncertain"), common:t("Common volume"), unchanged:t("Unchanged"),
  };
  function action(label: string, icon: ReactNode, click: () => void, active = false, disabled = false) {
    return <Button type="button" title={label} aria-label={label} aria-pressed={active} variant={active ? "secondary" : "ghost"} size="sm" onClick={click} disabled={disabled}>{icon}<span className="hidden lg:inline">{label}</span></Button>;
  }
  const expanded = data && Math.max(data.groupsA.size, data.groupsB.size) > 1;
  const warnOpen = data && [...data.all.values()].some(b => b.surface);
  const currentSection = section && data ? orientedSectionPlane(visibleBounds, section, fraction / 100, flipped, angles, sectionPoint) : null;
  const currentPoint = sectionPoint ?? (currentSection ? currentSection.projectPoint(visibleBounds.getCenter(new THREE.Vector3()), new THREE.Vector3()) : visibleBounds.getCenter(new THREE.Vector3())).toArray().map(v => v * 1000);
  const location = currentSection ? -currentSection.constant * 1000 : 0;

  const viewport = (ref: React.RefObject<HTMLCanvasElement | null>, name: string, second: boolean) =>
    <div className={"relative min-h-0 min-w-0 flex-1 overflow-hidden " + (swap !== second ? "order-1" : "order-0")}>
      <canvas ref={ref} aria-label={name} className="absolute inset-0 block size-full bg-card" />
      {!view && <div className="pointer-events-none absolute top-3 left-3 max-w-[90%] truncate rounded-md bg-background/90 px-2 py-1 font-semibold">{name}</div>}
    </div>;
  const buttons = <>
    {action(t("Fit view"), <RotateCcw/>, () => effects ? panes.current.forEach(p => p.fit(visibleBounds)) : view?.current?.frame())}
    <StylePicker below/>
    {action(t("Inspection tools"), <SlidersHorizontal/>, () => setTools(!tools), tools)}
    {action(t("Exit inspection"), <X/>, onClose)}
  </>;
  return <section data-testid="inspection-view" data-effects={effects} className="flex min-h-0 flex-1 flex-col">
    {!view && (
    <header className="flex flex-wrap items-center gap-1">
      <strong className="mr-auto flex items-center gap-2 pr-1"><Box size={17}/>{right ? t("Version comparison") : t("Model inspection")}</strong>
      {right && <>
        {action(t("Link cameras"), <Link2/>, () => {
          sync.current = !synced;
          if (sync.current && panes.current.length === 2) panes.current[1].apply(panes.current[0].pose());
          setSynced(sync.current);
        }, synced, overlay)}
        {action(t("Swap sides"), <ArrowLeftRight/>, () => setSwap(!swap), false, overlay)}
        {action(t("Highlight differences"), <Focus/>, () => setHighlight(!highlight), highlight)}
        {action(overlay ? t("Side by side") : t("Overlay"), overlay ? <Columns2/> : <Layers/>, () => setOverlay(!overlay), overlay)}
      </>}
      {buttons}
    </header>)}
    {right && highlight && scene && data && <div className="flex flex-wrap gap-x-4 gap-y-1 border-b px-3 py-2 text-[11px]">
      <strong>{useDiff ? t("Material difference") : t("Part comparison")}</strong>
      {[...(useDiff ? new Set(data.diff.map(i => i.status)) : scene.statuses)].map(k =>
        <span key={k} className="flex items-center gap-1"><i className="size-2.5" style={{backgroundColor: "#" + (palette[k] ?? palette.uncertain).toString(16)}}/>{labels[k] ?? k}</span>)}
      {!useDiff && !!data.diff.length && <span className="text-muted-foreground">{t("Overlay to see the exact material difference")}</span>}
    </div>}
    <div className="relative flex min-h-0 flex-1">
      {effects && <div className="flex min-w-0 flex-1 gap-px bg-border max-md:flex-col">
        {viewport(first, overlay && right ? left.name + " / " + right.name : left.name, false)}
        {right && !overlay && viewport(second, right.name, true)}
      </div>}
      {(!data || error) && <p role="alert" className="absolute inset-x-4 top-16 z-20 bg-background p-4 text-fail">{error || t("This preview is incomplete. Rebuild the model to inspect it.")} <Button variant="ghost" onClick={onClose}>{t("Close")}</Button></p>}
      {view && <ModelControls view={view} enabled={!!expanded || factor > 0} exploded={factor > 0} onExplode={animate}
        controls={effects ? {
          grid: visible => panes.current.forEach(pane => pane.setGrid(visible)),
          fit: () => panes.current.forEach(pane => pane.fit(visibleBounds)),
          zoomBy: amount => panes.current.forEach(pane => {
            const pose = pane.pose();
            pose.position.sub(pose.target).divideScalar(amount).add(pose.target);
            pane.apply(pose);
          }),
        } : undefined} />}
      {tools && data && <aside aria-label={t("Inspection tools")} className="absolute top-0 right-0 z-10 flex w-64 max-w-[90%] flex-col overflow-hidden bg-background">
        <div className="flex shrink-0 items-center justify-between border-b pl-3 pr-1 pb-1">
          <strong>{t("Inspection tools")}</strong>
          <Button variant="ghost" size="icon" aria-label={t("Close")} title={t("Close")} onClick={view ? onHideTools : () => setTools(false)}><X /></Button>
        </div>
        <div className="min-h-0 overflow-y-auto overscroll-contain">
        <div className="grid gap-3 border-b p-3">
          <div className="flex items-center justify-between font-semibold">{t("Section plane")}
            <Button variant={section ? "secondary" : "ghost"} size="sm" onClick={() => setSection(section ? null : "z")}>{section ? t("Turn off") : t("Turn on")}</Button>
          </div>
          {section && <>
            <div className="flex gap-1">
              {axes.map(a => <Button key={a} variant={section === a ? "secondary" : "ghost"} size="sm" onClick={() => {setSection(a); setAngles([0, 0, 0]); setSectionPoint(null);}}>{a}</Button>)}
              <Button className="ml-auto" variant={flipped ? "secondary" : "ghost"} size="sm" onClick={() => setFlipped(!flipped)}>{t("Flip side")}</Button>
            </div>
            {range(t("Position"), fraction, n => {setFraction(n); setSectionPoint(null);}, 0, location.toFixed(2) + " mm")}
            <VectorFields label={t("Section rotation (°)")} value={angles} change={setAngles} min={-180} max={180}/>
            <VectorFields label={t("Section point (mm)")} value={currentPoint} change={setSectionPoint}/>
            <Button size="sm" variant="ghost" onClick={() => {setAngles([0,0,0]); setFraction(50); setSectionPoint(null); setFlipped(false);}}>{t("Reset section")}</Button>
            {warnOpen && <span className="text-focus">{t("Open surfaces show contours only.")}</span>}
          </>}
          <Button size="sm" variant={distinguish ? "secondary" : "ghost"} aria-pressed={distinguish} onClick={() => setDistinguish(!distinguish)}>{t("Distinguish parts by color")}</Button>
          {range(t("Overall opacity"), opacity, n => { setOpacity(n); setLocal({}); }, 5)}
        </div>
        {expanded && !useDiff && <div className="grid gap-3 border-b p-3">
          <div className="flex items-center justify-between font-semibold">{t("Exploded view")}
            <Button size="sm" variant="secondary" onClick={animate}>{factor ? t("Reassemble") : t("Explode")}</Button>
          </div>
          <div className="flex gap-1">
            {(["auto", ...axes] as const).map(a =>
              <Button key={a} variant={a === direction ? "secondary" : "ghost"} className="flex-1" size="sm" onClick={() => setDirection(a)}>{a === "auto" ? t("Auto") : a}</Button>)}
          </div>
          {range(t("Separation"), factor, n => {cancelAnimationFrame(animation.current); setFactor(n);})}
          <Numeric label={t("Separation (%)")} value={factor} min={0} max={100} step={1} change={n => {cancelAnimationFrame(animation.current); setFactor(n);}}/>
          <VectorFields label={t("Explosion axis scale")} value={spreadScale} change={setSpreadScale} min={0} max={5}/>
          <Button size="sm" variant="ghost" onClick={() => {cancelAnimationFrame(animation.current); setFactor(0); setSpreadScale([1,1,1]); setComponentOffsets({});}}>{t("Reset explosion")}</Button>
        </div>}
        {!right && <MotionControls motion={motion} values={jointValues} change={setJointValues} error={motionError}/>}
        {!useDiff && <>
          <div className="flex items-center justify-between gap-2 px-3 py-2">
            <strong>{t("Parts")} · {data.all.size}</strong>
            <Button size="sm" variant="ghost" onClick={() => {setHidden(new Set()); setSelected("");}}>{t("Show all parts")}</Button>
          </div>
          <div className="shrink-0 px-2">
            {[...data.all.values()].map(b => {
              const fixed = pinned.has(b.component) || ground.has(b.component);
              const name = b.name || b.id;
              const shown = !hidden.has(b.id);
              return <div key={b.id} className={"flex items-center gap-1 px-1 " + (selected === b.id ? "bg-accent text-name" : "")}>
                <button title={shown ? t("Hide part") : t("Show part")} aria-label={(shown ? t("Hide part") : t("Show part")) + " " + name}
                  className="p-1.5 hover:text-focus" onClick={() => setHidden(toggle(hidden, b.id))}>{shown ? <Eye size={14}/> : <EyeOff size={14}/>}</button>
                <button className="min-w-0 flex-1 truncate py-2 text-left hover:text-focus" title={b.id} onClick={() => setSelected(selected === b.id ? "" : b.id)}>{name}</button>
                {expanded && <button disabled={ground.has(b.component)} className={"p-1.5 " + (fixed ? "text-name" : "text-muted-foreground hover:text-focus")}
                  title={ground.has(b.component) ? t("Grounded") : t("Keep component fixed")} aria-label={t("Keep component fixed") + " " + name}
                  aria-pressed={fixed} onClick={() => setPinned(toggle(pinned, b.component))}><Pin size={13} fill={fixed ? "currentColor" : "none"}/></button>}
              </div>;
            })}
          </div>
          {selected && data.all.has(selected) && <div className="grid gap-3 border-t p-3">
            <span className="truncate text-name" title={selected}>{selected}</span>
            {distinguish && <span className="flex items-center gap-2"><span className="size-3 rounded-full" style={{background: "#" + colors.get(selected)?.getHexString()}}/>{data.all.get(selected)!.name}</span>}
            {!ground.has(data.all.get(selected)!.component) && !pinned.has(data.all.get(selected)!.component) && <VectorFields label={t("Component offset (mm)")} value={componentOffsets[data.all.get(selected)!.component] ?? [0,0,0]}
              change={value => setComponentOffsets({...componentOffsets, [data.all.get(selected)!.component]: value})}/>}
            {range(t("Part opacity"), local[selected] ?? opacity, n => setLocal({...local, [selected]: n}), 5)}
            <Button variant="secondary" size="sm" onClick={() => {
              setHidden(new Set([...data.all.keys()].filter(k => k !== selected)));
              const target = data.all.get(selected)!;
              const shift = data.a.includes(target) ? displacements?.left : displacements?.right;
              const bounds = target.bounds.clone().translate(shift!.get(target.component)!);
              panes.current.forEach(p => p.fit(bounds));
            }}><Maximize/>{t("Isolate and fit")}</Button>
          </div>}
        </>}
        </div>
      </aside>}
    </div>
    {details}
  </section>;
}
