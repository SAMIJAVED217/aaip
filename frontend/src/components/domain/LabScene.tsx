"use client";

import { useMemo } from "react";
import { LabScenery } from "@/components/domain/LabScenery";
import { flown, lotsOf, passes } from "@/lib/scenery";
import { pointAt, type solverPicture, teamColor, tooClose, type TimedPoint } from "@/lib/team";

type Ring = [number, number][];
export type Scene = {
  width: number; height: number; cell_m: number; levels_m: number[]; sep_h_m: number; sep_v_m: number;
  roads: Ring[][];
  obstacles: { name: string; top_m: number | null; air_only: boolean; rings: Ring[][] }[];
  lanes: Record<string, Ring>;
  drones: { id: string; start: number[]; goal: number[]; drives: boolean; radius_m?: number; kind?: string }[];
  mission?: string;
  // city deliveries only
  gap_m?: number;
  hubs?: Ring[][][];
  zones?: { name: string; from_s: number; until_s: number; top_m: number; rings: Ring[][] }[];
};
export type LabResult = {
  duration_s: number; energy_wh: number; states: number; solve_s: number; proven_optimal: boolean | null; clock_step_s: number | null;
  drones: { id: string; path: TimedPoint[]; battery_used_pct: number; driving_s: number; flying_s: number }[];
  check: { ok: boolean; conflicts: number; min_separation_m: number | null };
  repair?: { first_conflicts: number; rounds: number } | null;
  city?: { total_time_s: number; first_conflicts: number | null; repair_rounds: number };
  observe: null | {
    range_m: number; cell_m: number; coverage_pct: number; ground: [number, number][];
    posts: { drone: string; round: number; x: number; y: number; start_s: number; end_s: number; sees: number[] }[];
  };
};

const d = (polys: Ring[][]) => polys.map((p) => p.map((r) => `M${r.map((q) => q.join(",")).join("L")}Z`).join("")).join("");

/** Runs of one movement kind, so that flying can be drawn dashed and driving solid. */
function stretches(path: number[][]) {
  const out: { air: boolean; pts: string[] }[] = [];
  for (let i = 1; i < path.length; i++) {
    const [p, q] = [path[i - 1], path[i]];
    const air = Math.max(p[3], q[3]) > 0;
    if (!out.length || out[out.length - 1].air !== air) out.push({ air, pts: [`${p[1]},${p[2]}`] });
    out[out.length - 1].pts.push(`${q[1]},${q[2]}`);
  }
  return out;
}

export function LabScene({ scene, result, t, picture }: { scene: Scene; result: LabResult | null; t: number; picture: ReturnType<typeof solverPicture> }) {
  const { width: w, height: h } = scene;
  const u = Math.max(w, h) / 400; // one drawing unit, whatever the size of the scene
  const top = scene.levels_m[scene.levels_m.length - 1];
  const cars = scene.drones.some((x) => x.drives);
  const lines = result ? result.drones.map((x) => ({ id: x.id, path: x.path as number[][] })) : [...picture.paths].map(([id, path]) => ({ id, path }));
  const color = (id: string) => teamColor(Math.max(0, scene.drones.findIndex((x) => x.id === id)));
  const now = scene.drones.map((x, i) => {
    const path = result?.drones[i].path;
    return path ? pointAt(path, t) : { a: x.start[0], b: x.start[1], z: x.start[2], moving: false };
  });
  const near = new Set<number>();
  now.forEach((p, i) => now.forEach((q, j) => {
    if (i < j && tooClose(scene, i, j, p, q)) { near.add(i); near.add(j); }
  }));
  const obs = result?.observe;
  const started = obs ? obs.posts.filter((p) => p.start_s <= t).length : 0;
  const seen = useMemo(() => new Set(obs ? obs.posts.filter((p) => p.start_s <= t).flatMap((p) => p.sees) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only changes when another post starts observing
    [obs, started]);
  const ground = useMemo(() => obs?.ground.map(([x, y], i) => seen.has(i) && (
    <rect key={i} x={x - obs.cell_m / 2} y={y - obs.cell_m / 2} width={obs.cell_m} height={obs.cell_m} fill="#2dd4bf" opacity={0.28} />
  )), [obs, seen]);
  const lanes = useMemo(() => passes(scene, result), [scene, result]);
  const roads = useMemo(() => d(scene.roads), [scene]);
  const watching = obs?.posts.filter((p) => p.start_s <= t && t < p.end_s) ?? [];
  return (
    <div>
      <svg viewBox={`0 0 ${w} ${h}`} className="max-h-[62vh] w-full rounded-md bg-[#0a1626]" role="img" aria-label="Top view of the test problem" data-testid="lab-scene">
        <defs>
          <pattern id="nofly" width={6 * u} height={6 * u} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1={0} y1={0} x2={0} y2={6 * u} stroke="#f0605d" strokeWidth={1.2 * u} opacity={0.35} />
          </pattern>
        </defs>
        <g transform={`matrix(1 0 0 -1 0 ${h})`}>
          <LabScenery scene={scene} roads={roads} />
          {ground}
          {scene.obstacles.filter((o, i) => scene.zones || !lotsOf(o, i, scene)).map((o) => (
            <path key={o.name} d={d(o.rings)} fillRule="evenodd" fill={o.air_only ? "url(#nofly)" : o.top_m === null ? "#f0605d55" : "#5d7491"} stroke={o.air_only ? "none" : o.top_m === null ? "#f0605d" : "#8da3bc"} strokeWidth={0.6 * u}>
              <title>{o.air_only ? "No flying here" : o.top_m === null ? `${o.name}: closed at every height` : `${o.name}: ${o.top_m} m high`}</title>
            </path>
          ))}
          {scene.hubs?.map((r, i) => <path key={i} d={d(r)} fill="#2dd4bf33" stroke="#2dd4bf" strokeWidth={u}><title>{`Hub ${i + 1}`}</title></path>)}
          {scene.zones?.map((z) => {
            const closed = !!result && z.from_s <= t && t < z.until_s;
            return <path key={z.name} d={d(z.rings)} fill={closed ? "#f0605d55" : "none"} stroke="#f0605d" strokeWidth={u} strokeDasharray={closed ? undefined : `${4 * u}`}><title>{`${z.name}: closed from ${z.from_s} to ${z.until_s} s`}</title></path>;
          })}
          {Object.entries(scene.lanes).map(([id, l]) => <polyline key={id} points={l.map((q) => q.join(",")).join(" ")} stroke="#8da3bc" strokeWidth={0.6 * u} strokeDasharray={`${3 * u}`} opacity={0.6} fill="none" />)}
          {lanes.map((q, i) => {
            const v = flown(q, t);
            return v > 0 && <line key={i} data-testid="lane-flown" x1={q.from[0]} y1={q.from[1]} x2={q.from[0] + (q.to[0] - q.from[0]) * v} y2={q.from[1] + (q.to[1] - q.from[1]) * v} stroke={teamColor(q.drone)} strokeWidth={2.6 * scene.cell_m} opacity={0.4} />;
          })}
          {obs?.posts.map((q) => (
            <g key={`${q.drone}-${q.round}`} data-testid="lab-post" transform={`translate(${q.x} ${q.y}) scale(${obs.cell_m})`}>
              <circle r={0.38} fill="none" stroke={color(q.drone)} strokeWidth={0.07} />
              <path d="M-0.15,-0.11h0.3v0.2h-0.09v0.06h-0.12v-0.06h-0.09Z" fill="#ffffff" /><circle r={0.06} cy={-0.01} fill="#1b2430" />
            </g>
          ))}
          {!result && picture.seen.map((q, i) => <circle key={i} cx={q[0]} cy={q[1]} r={1.4 * u} fill={picture.active ? color(picture.active) : "#8da3bc"} opacity={0.45} />)}
          {lines.map(({ id, path }) => stretches(path).map((s, i) => (
            <polyline key={`${id}-${i}`} points={s.pts.join(" ")} fill="none" stroke={color(id)} strokeWidth={1.3 * u} strokeLinejoin="round" opacity={0.6} strokeDasharray={cars && s.air ? `${4 * u} ${3 * u}` : undefined} />
          )))}
          {scene.drones.map((x, i) => <rect key={x.id} x={x.goal[0] - 4 * u} y={x.goal[1] - 4 * u} width={8 * u} height={8 * u} fill="none" stroke={teamColor(i)} strokeWidth={u}><title>{`Goal of ${x.id}`}</title></rect>)}
          {watching.map((p) => {
            const [r0, a] = [obs!.range_m, t * 1.6], tip = (b: number) => `${p.x + r0 * Math.cos(b)},${p.y + r0 * Math.sin(b)}`, s0 = obs!.cell_m * 0.86;
            return (
              <g key={`${p.drone}-${p.round}`}>
                <path d={p.sees.map((n) => { const [x, y] = obs!.ground[n]; return `M${x - s0 / 2},${y - s0 / 2}h${s0}v${s0}h${-s0}Z`; }).join("")} fill={color(p.drone)} opacity={0.5} />
                <path d={`M${p.x},${p.y}L${tip(a - 0.35)}A${r0},${r0} 0 0,1 ${tip(a + 0.35)}Z`} fill="#ffffff" opacity={0.3} />
                <circle cx={p.x} cy={p.y} r={r0} fill="none" stroke={color(p.drone)} strokeWidth={0.8 * u} />
              </g>
            );
          })}
        </g>
        {now.map((p, i) => {
          const r = (5.5 + 3 * (top ? p.z / top : 0)) * u;
          return (
            <g key={scene.drones[i].id} transform={`translate(${p.a} ${h - p.b})`} data-testid="lab-vehicle">
              {p.z > 0 && <ellipse cx={3 * u} cy={4 * u} rx={r} ry={r} fill="#000" opacity={0.35} />}
              {near.has(i) && <circle r={r + 4 * u} fill="none" stroke="#f0605d" strokeWidth={2 * u} />}
              <circle r={r} fill={teamColor(i)} stroke={p.z > 0 ? "#ffffff" : "#06121f"} strokeWidth={1.2 * u} />
              <text textAnchor="middle" dy={2.4 * u} fontSize={7 * u} fontWeight={700} fill="#06121f">{i + 1}</text>
              <title>{`${scene.drones[i].id}: ${p.z > 0 ? `flying at ${p.z.toFixed(2)} m` : cars ? "on the ground" : "landed"}`}</title>
            </g>
          );
        })}
      </svg>
      <p className="px-1 pt-1.5 text-[11.5px] text-muted">
        {cars ? "Solid line = driving · dashed = flying · white edge = in the air · red hatching = no flying" : scene.zones ? "Larger circle = higher · green = hub · red = no-fly zone, filled while closed · grey = buildings" : "Larger circle = higher · red = closed at every height · dashes = survey lanes" + (lanes.length ? ", coloured once flown" : "")} · square = goal
        {obs ? " · camera sign = observation post · coloured ground = seen by a camera now · green = already observed" : ""}{result && !result.check.ok ? " · red ring = too close" : ""}{scene.zones || scene.mission === "crossing" ? "" : ` · ${scene.mission === "site" ? "solar panels, tracks and sea wall" : "trees, water, lamps and building styles"} are decoration`}
      </p>
    </div>
  );
}

export function ObservedShare({ observe, t }: { observe: NonNullable<LabResult["observe"]>; t: number }) {
  const seen = new Set(observe.posts.filter((p) => p.start_s <= t).flatMap((p) => p.sees));
  return <p className="px-1 text-[12px]">Observed so far: <b className="tabular-nums" data-testid="observed">{((seen.size / observe.ground.length) * 100).toFixed(1)}%</b> of the open ground</p>;
}
