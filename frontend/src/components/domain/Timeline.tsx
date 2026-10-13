"use client";

import { useMemo } from "react";
import { CATEGORY_COLORS, cn, fmtTime } from "@/lib/format";
import type { EventRec, Observation } from "@/lib/types";

export type Gap = { source_id: string; source_name: string; start: string; end: string; minutes: number; ongoing: boolean };

export function Timeline({
  start, end, observations, events, gaps, selectedId, onSelect, pinned = [],
}: {
  start: string; end: string; observations: Observation[]; events: EventRec[]; gaps: Gap[];
  selectedId?: string | null; onSelect: (type: "observation" | "event", id: string, shift?: boolean) => void; pinned?: string[];
}) {
  const t0 = new Date(start).getTime();
  const t1 = new Date(end).getTime();
  const x = (iso: string) => Math.max(0, Math.min(100, ((new Date(iso).getTime() - t0) / (t1 - t0)) * 100));
  const ticks = useMemo(() => {
    const out: { pct: number; label: string }[] = [];
    const span = t1 - t0;
    const step = span > 4 * 86400e3 ? 24 * 3600e3 : span > 36 * 3600e3 ? 12 * 3600e3 : span > 12 * 3600e3 ? 4 * 3600e3 : 3600e3;
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
      out.push({ pct: ((t - t0) / span) * 100, label: fmtTime(new Date(t).toISOString()) });
    }
    return out;
  }, [t0, t1]);
  const gapSources = Array.from(new Set(gaps.map((g) => g.source_name)));

  return (
    <div className="select-none" data-testid="timeline">
      <div className="relative ml-[132px] h-5 border-b border-line text-[10px] text-faint">
        {ticks.map((t) => (
          <span key={t.pct} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${t.pct}%` }}>{t.label}</span>
        ))}
      </div>
      <Row label="Events">
        {events.map((e) => {
          if (!e.first_observed_at || !e.last_observed_at) return null;
          const a = x(e.first_observed_at), b = x(e.last_observed_at);
          return (
            <button key={e.id} title={`${e.id} · ${e.title} (${e.status})`} onClick={() => onSelect("event", e.id)}
              className={cn("absolute top-1.5 h-3 rounded-full border",
                e.status === "Conflicting" ? "border-bad bg-bad/30" : "border-accent/60 bg-accent/20",
                selectedId === e.id && "ring-2 ring-accent")}
              style={{ left: `${a}%`, width: `max(${b - a}%, 10px)` }} />
          );
        })}
      </Row>
      <Row label="Observations">
        {observations.map((o) => (
          <button key={o.id} title={`${o.id} · ${fmtTime(o.observed_at)} · ${o.title}`} onClick={(ev) => onSelect("observation", o.id, ev.shiftKey)}
            aria-label={`Observation ${o.id}`}
            className={cn("absolute top-1 size-4 -translate-x-1/2 rounded-full border border-black/50",
              o.information_class !== "observed_fact" && "opacity-60",
              (selectedId === o.id || pinned.includes(o.id)) && "z-10 ring-2 ring-white")}
            style={{ left: `${x(o.observed_at)}%`, background: CATEGORY_COLORS[o.category] ?? "#cbd5e1" }} />
        ))}
      </Row>
      {gapSources.map((name) => (
        <Row key={name} label={name} muted>
          {gaps.filter((g) => g.source_name === name).map((g, i) => (
            <div key={i} title={`No data from ${g.source_name}: ${fmtTime(g.start)} → ${g.ongoing ? "now (ongoing)" : fmtTime(g.end)} (${g.minutes} min)`}
              className={cn("absolute top-2 h-2 rounded-sm", g.ongoing ? "bg-bad/70" : "bg-warn/60")}
              style={{ left: `${x(g.start)}%`, width: `max(${x(g.end) - x(g.start)}%, 3px)` }} />
          ))}
        </Row>
      ))}
      <div className="ml-[132px] mt-1.5 flex flex-wrap gap-3 text-[10.5px] text-faint">
        <span><span className="mr-1 inline-block h-2 w-4 rounded-sm bg-warn/60 align-middle" />Data gap (resolved)</span>
        <span><span className="mr-1 inline-block h-2 w-4 rounded-sm bg-bad/70 align-middle" />Ongoing gap</span>
        <span>Click a dot or bar to select · shift-click observations to compare two</span>
      </div>
    </div>
  );
}

function Row({ label, children, muted }: { label: string; children: React.ReactNode; muted?: boolean }) {
  return (
    <div className="flex items-center border-b border-line/50">
      <div className={cn("w-[132px] shrink-0 truncate pr-2 text-[11px]", muted ? "text-faint" : "text-muted")} title={label}>{label}</div>
      <div className="relative h-6 flex-1">{children}</div>
    </div>
  );
}
