import { useEffect, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { cycleValues, type Motion } from "./motion";
import { Numeric, ToolSection } from "./controls";

export function MotionControls({ motion, values, change, error }: {
  motion?: Motion; values: Record<string, number>; change: (values: Record<string, number>) => void; error: string;
}) {
  const { t } = useI18n();
  const [playing, setPlaying] = useState(false);
  const [phase, setPhase] = useState(0);
  const [speed, setSpeed] = useState(1);
  useEffect(() => {
    if (!playing || !motion || error) return;
    let raf = 0, previous = performance.now(), progress = phase;
    function tick(now: number) {
      // Ignore long hidden-tab gaps; returning to the page never jumps the mechanism.
      progress = (progress + Math.min(.1, (now - previous) / 1000) * speed / motion!.duration) % 1;
      previous = now;
      setPhase(progress);
      change(cycleValues(motion!, progress));
      raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // phase is sampled when playback begins; each frame owns the next phase.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, motion, speed, error, change]);
  return <ToolSection title={t("Motion inspection")}>
    {!motion ? <p className="text-xs text-muted-foreground">{t("No motion is declared for this model. Ask the Agent to define its moving joints.")}</p>
      : error ? <p role="alert" className="text-fail">{t(error)}</p> : <>
        <div className="flex gap-1">
          <Button size="sm" variant="secondary" onClick={() => {
            if (!playing) change(cycleValues(motion, phase));
            setPlaying(!playing);
          }}>{playing ? <Pause/> : <Play/>}{t(playing ? "Pause motion" : "Loop motion")}</Button>
          <Button size="sm" variant="ghost" aria-label={t("Reset motion")} onClick={() => {
            setPlaying(false); setPhase(0); change(Object.fromEntries(motion.joints.map(j => [j.id, j.rest])));
          }}><RotateCcw/></Button>
        </div>
        <Numeric label={t("Playback speed")} value={speed} change={setSpeed} min={.1} max={4}/>
        <label className="grid gap-1 text-xs">{t("Cycle progress")}<input aria-label={t("Cycle progress")} type="range" min={0} max={1} step={.001} value={phase}
          onChange={e => {setPlaying(false); setPhase(e.target.valueAsNumber); change(cycleValues(motion, e.target.valueAsNumber));}}/></label>
        {motion.joints.map(joint => <div key={joint.id} className="grid gap-1">
          <Numeric label={`${joint.label} (${joint.kind === "revolute" ? "°" : "mm"})`} value={values[joint.id] ?? joint.rest} min={joint.min} max={joint.max}
            change={n => {setPlaying(false); change({...values, [joint.id]: n});}}/>
          <input type="range" aria-label={joint.label} min={joint.min} max={joint.max} step="any"
            value={values[joint.id] ?? joint.rest} onChange={e => {setPlaying(false); change({...values, [joint.id]: e.target.valueAsNumber});}}/>
        </div>)}
      </>}
  </ToolSection>;
}
