// Shared by the mission team planner and the 3D MAPF Solver: timed paths, live solver jobs and playback.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage } from "./api";

/** [seconds, a, b, height]: a, b are lat, lon for missions and x, y in metres for the lab. */
export type TimedPoint = [number, number, number, number];

export const TEAM_COLORS = ["#22d3ee", "#f5b544", "#a78bfa", "#34d399", "#f472b6", "#60a5fa", "#fb923c", "#e2e8f0", "#bef264", "#f87171"];

/** Ten distinct colours, then hues that stay far apart for neighbouring numbers. */
export const teamColor = (i: number) => (i < TEAM_COLORS.length ? TEAM_COLORS[i] : `hsl(${Math.round((i * 137.5) % 360)}, ${i % 2 ? 85 : 65}%, ${[62, 50, 74][i % 3]}%)`);

export type SolverEvent = {
  kind: "scene" | "grid" | "assigned" | "posts" | "journeys" | "trip" | "order" | "searched" | "order_done" | "order_failed" | "considered" | "bound" | "ilp" | "repair" | "checked";
  at_s: number;
  [key: string]: unknown;
};

type JobView<R> = { id: string; status: "running" | "done" | "failed"; events: SolverEvent[]; next: number; error: string | null; result: R | null };
type Job<R> = { status: "starting" | "running" | "done" | "failed"; events: SolverEvent[]; error: string | null; result: R | null };

/** The replay of a whole run takes about this long at most, however many steps it has and however slowly they are drawn. */
const REPLAY_MS = 9000;

/** Starts a solver job and follows it. `shown` replays events slowly enough to watch; the solver itself is faster. */
export function useSolverJob<R>(url: string) {
  const [job, setJob] = useState<Job<R> | null>(null);
  const [replayed, setShown] = useState(0);
  const [skipped, setSkipped] = useState(false);
  const run = useRef(0);
  const last = useRef<number | null>(null); // when the last step was shown; null while there is nothing to show
  useEffect(() => () => { run.current += 1; }, []);

  const start = useCallback(async (body: unknown) => {
    const mine = ++run.current;
    const events: SolverEvent[] = [];
    setShown(0);
    setSkipped(false);
    setJob({ status: "starting", events, error: null, result: null });
    try {
      const { id } = await api.post<{ id: string }>(url, body);
      let after = 0;
      while (mine === run.current) {
        const v = await api.get<JobView<R>>(`${url}/${id}`, { after });
        if (mine !== run.current) return;
        after = v.next;
        events.push(...v.events);
        setJob({ status: v.status, events: [...events], error: v.error, result: v.result });
        if (v.status !== "running") return;
        await new Promise((r) => setTimeout(r, 300));
      }
    } catch (e) {
      if (mine === run.current) setJob({ status: "failed", events: [...events], error: errorMessage(e), result: null });
    }
  }, [url]);

  const total = job?.events.length ?? 0;
  const shown = skipped ? total : replayed;
  useEffect(() => {
    if (shown >= total) { last.current = null; return; }
    last.current ??= performance.now();
    const step = Math.min(450, REPLAY_MS / total);
    const t = setTimeout(() => {
      const now = performance.now(), due = Math.max(1, Math.floor((now - last.current!) / step)); // more than one if drawing was slow
      last.current = now;
      setShown((s) => Math.min(total, s + due));
    }, Math.max(60, step));
    return () => clearTimeout(t);
  }, [shown, total]);

  return {
    job, start,
    events: job?.events.slice(0, shown) ?? [],
    skip: () => setSkipped(true),
    replaying: shown < total,
    busy: job?.status === "starting" || job?.status === "running",
    finished: !!job && (job.status === "done" || job.status === "failed") && shown >= total,
  };
}

/** What the replayed events add up to: the paths found in the current attempt and the last search. */
export function solverPicture(events: SolverEvent[]) {
  const paths = new Map<string, number[][]>();
  let seen: number[][] = [];
  let active: string | null = null;
  let repairs = 0;
  for (const e of events) {
    if (e.kind === "order" || e.kind === "trip" || (e.kind === "considered" && paths.size)) { paths.clear(); seen = []; }
    if (e.kind === "searched" || e.kind === "considered") {
      active = e.drone as string;
      seen = e.seen as number[][];
      if (e.path) paths.set(active, e.path as number[][]);
    }
    if (e.kind === "repair") {
      repairs += 1;
      active = null;
      for (const [id, path] of Object.entries(e.paths as Record<string, number[][]>)) paths.set(id, path);
    }
    if (e.kind === "order_done" || e.kind === "checked") { seen = []; active = null; }
  }
  return { paths, seen, active, repairs };
}

export function describeEvent(e: SolverEvent): string | null {
  const n = (k: string) => Number(e[k] ?? 0);
  switch (e.kind) {
    case "grid": return `Built the 3D grid: ${n("vertices").toLocaleString("en")} places`;
    case "posts": return `ILP chose ${(e.posts as unknown[]).length} observation posts`;
    case "trip": return e.home ? `Trip ${n("number")} of ${n("trips")}: everyone goes home` : `Trip ${n("number")} of ${n("trips")}: to the observation posts`;
    case "journeys": return `Shared the posts: each of ${n("cars")} cars gets one trip with ${n("stops")} ${n("stops") === 1 ? "stop" : "stops"} and the way home`;
    case "assigned": {
      const lanes = Object.values(e.assignment as Record<string, string[]>).reduce((s, v) => s + v.length, 0);
      return lanes ? `ILP shared ${lanes} survey lanes among the drones` : null;
    }
    case "order": return `Attempt ${n("number")}: planning in the order ${(e.drones as string[]).slice(0, 10).join(", ")}${(e.drones as string[]).length > 10 ? " …" : ""}`;
    case "searched":
      if (!e.path) return `${e.drone}: ${e.reason ?? "no path"}`;
      return n("states") ? `${e.drone}: SIPP found a path after ${n("states").toLocaleString("en")} states` : `${e.drone}: path taken from the ILP`;
    case "order_done": return `Attempt ${n("number")} is conflict-free and finishes after ${n("finish_s").toFixed(0)} s (best ${n("best_s").toFixed(0)} s)`;
    case "order_failed": return `Attempt ${n("number")} failed: ${e.reason}`;
    case "considered": return `${e.drone}: ${n("states")} places can be part of a cheapest plan`;
    case "bound": return `One-by-one plan costs ${n("extra_cost").toFixed(2)} more than cars without traffic; the ILP looks for better`;
    case "ilp": return `ILP with ${n("variables").toLocaleString("en")} yes/no choices and ${n("constraints").toLocaleString("en")} rules: ${e.status}`;
    case "repair": {
      const left = n("conflicts") === 1 ? "1 conflict" : `${n("conflicts")} conflicts`, who = e.drones as string[];
      if (!n("number")) return `First plans are ready: ${left} to repair`;
      return `Repair round ${n("number")}: replanned ${who.slice(0, 6).join(", ")}${who.length > 6 ? " …" : ""}; ${left} left`;
    }
    case "checked": return e.ok ? "Independent checker: safe" : "Independent checker: conflicts found";
    default: return null;
  }
}

/** Position on a timed path at time t. */
export function pointAt(path: TimedPoint[], t: number): { a: number; b: number; z: number; moving: boolean } {
  let lo = 0, hi = path.length - 1;
  if (t >= path[hi][0]) return { a: path[hi][1], b: path[hi][2], z: path[hi][3], moving: false };
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (path[mid][0] <= t) lo = mid; else hi = mid;
  }
  const p = path[lo], q = path[hi];
  const u = q[0] > p[0] ? Math.max(0, (t - p[0]) / (q[0] - p[0])) : 0;
  return { a: p[1] + u * (q[1] - p[1]), b: p[2] + u * (q[2] - p[2]), z: p[3] + u * (q[3] - p[3]), moving: p[1] !== q[1] || p[2] !== q[2] || p[3] !== q[3] };
}

type Place = { a: number; b: number; z: number };

/** Do two vehicles break the separation rule? Drones of different sizes keep a free gap between their hulls. */
export function tooClose(s: { sep_h_m: number; sep_v_m: number; gap_m?: number; drones: { radius_m?: number }[] }, i: number, j: number, p: Place, q: Place) {
  const across = Math.hypot(p.a - q.a, p.b - q.b), up = Math.abs(p.z - q.z);
  if (s.gap_m !== undefined) return Math.hypot(across, up) < (s.drones[i].radius_m! + s.drones[j].radius_m! + s.gap_m) * 0.999;
  return across < s.sep_h_m * 0.999 && up < s.sep_v_m * 0.999;
}

/** Clock for replaying a plan, at `speed` times real time. */
export function usePlayback(duration: number, initialSpeed: number) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(initialSpeed);
  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      const step = ((now - last) / 1000) * speed;
      last = now;
      setT((v) => Math.min(duration, v + step));
    }, 50);
    return () => clearInterval(timer);
  }, [playing, speed, duration]);
  const ended = t >= duration;
  return {
    t, speed, setSpeed, playing: playing && !ended,
    seek: (v: number) => setT(v),
    toggle: () => { if (ended) { setT(0); setPlaying(true); } else setPlaying((p) => !p); },
    restart: () => { setT(0); setPlaying(true); },
  };
}
export type Playback = ReturnType<typeof usePlayback>;
