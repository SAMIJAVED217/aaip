"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef } from "react";
import { Button } from "@/components/ui";
import { describeEvent, type Playback, type SolverEvent } from "@/lib/team";

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function PlaybackBar({ play, duration, speeds }: { play: Playback; duration: number; speeds: number[] }) {
  return (
    <div className="flex flex-wrap items-center gap-3 px-2 py-2">
      <Button size="sm" variant="primary" onClick={play.toggle}>
        {play.playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />} {play.playing ? "Pause" : "Play"}
      </Button>
      <input type="range" aria-label="Time in the plan" className="min-w-32 flex-1 accent-[#22d3ee]" min={0} max={duration} step="any"
        value={play.t} onChange={(e) => play.seek(Number(e.target.value))} />
      <span className="text-[12px] tabular-nums text-muted" data-testid="playback-clock">{clock(play.t)} / {clock(duration)}</span>
      <label className="flex items-center gap-1.5 text-[12px] text-muted">Speed
        <select className="rounded border border-line bg-panel-2 px-1.5 py-1 text-ink" value={play.speed} onChange={(e) => play.setSpeed(Number(e.target.value))}>
          {speeds.map((s) => <option key={s} value={s}>{s === 1 ? "1× (real time)" : `${s}×`}</option>)}
        </select>
      </label>
    </div>
  );
}

export function SolverLog({ events, waiting, onSkip }: { events: SolverEvent[]; waiting: boolean; onSkip?: () => void }) {
  const box = useRef<HTMLOListElement>(null);
  useEffect(() => { box.current?.scrollTo({ top: box.current.scrollHeight }); }, [events.length]);
  const lines = events.map((e) => ({ at: e.at_s, text: describeEvent(e) })).filter((l) => l.text);
  return (
    <div>
      <ol ref={box} className="max-h-64 space-y-1 overflow-y-auto text-[12px]" aria-label="Solver steps" data-testid="solver-log">
        {lines.map((l, i) => (
          <li key={i} className="flex gap-2"><span className="w-14 shrink-0 text-right tabular-nums text-faint">{l.at.toFixed(2)} s</span><span>{l.text}</span></li>
        ))}
        {waiting && <li className="pl-16 text-muted">Solver is working…</li>}
      </ol>
      {onSkip && <div className="mt-2 flex items-center justify-between gap-2 text-[11.5px] text-faint">
        <span>Times are the solver&apos;s own. The steps are shown more slowly so you can follow them.</span>
        <Button size="sm" variant="ghost" onClick={onSkip}>Skip to result</Button>
      </div>}
    </div>
  );
}
