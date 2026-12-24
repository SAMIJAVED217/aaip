"use client";

import { useQuery } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { PlaybackBar, SolverLog } from "@/components/domain/TeamPlayer";
import { OpsMap } from "@/components/map/OpsMap";
import { DEFAULT_LAYERS, type MapConfig, type MapData } from "@/components/map/types";
import { Badge, Button, Card, Notice, SimBadge, Table, Td, Th } from "@/components/ui";
import { api } from "@/lib/api";
import { pointAt, solverPicture, TEAM_COLORS, usePlayback, useSolverJob } from "@/lib/team";
import type { Aircraft, MissionDetail, Route, TeamPlan } from "@/lib/types";

const LAYERS = { ...DEFAULT_LAYERS, observations: false, events: false, sources: false, weather: false, missionRoutes: false, sectors: false, drones: false, photos: false };
const swap = (p: number[][]) => p.map(([lat, lon]) => [lon, lat]);

/** One map line per drone, in its team colour. */
export function teamRoutes(team: TeamPlan) {
  return team.drones.map((d, i) => ({ id: d.aircraft_id, coords: [d.path.map((w) => [w[2], w[1]])], color: TEAM_COLORS[i % 10], label: d.callsign }));
}

/** Closest two drones that are not already separated by height, in metres. */
function closest(points: { a: number; b: number; z: number }[], sepV: number): number | null {
  let best = Infinity;
  points.forEach((p, i) => points.slice(i + 1).forEach((q) => {
    if (Math.abs(p.z - q.z) >= sepV - 0.05 || (p.z === 0 && q.z === 0)) return;
    best = Math.min(best, Math.hypot((p.a - q.a) * 111_195, (p.b - q.b) * 111_195 * Math.cos((p.a * Math.PI) / 180)));
  }));
  return Number.isFinite(best) ? best : null;
}

/** Map, playback and per-drone table of a stored team plan. */
export function TeamRouteView({ m, route, cfg, feats }: { m: MissionDetail; route: Route; cfg?: MapConfig; feats?: MapData }) {
  const team = route.metrics.team!;
  const play = usePlayback(team.duration_s, 10);
  const now = team.drones.map((d) => pointAt(d.path, play.t));
  const routes = useMemo(() => teamRoutes(team), [team]);
  const gap = closest(now, team.sep_v_m);
  return (
    <Card title={`Map — ${route.name}`} subtitle="Each colour is one drone · press Play to watch the timed plan" bodyClassName="p-1.5" className="min-w-0" actions={<SimBadge />}>
      {cfg && <OpsMap config={cfg} data={feats} height={430} layers={LAYERS} focusPolygon={m.area.boundary.coordinates[0]} routes={routes}
        gaps={route.metrics.gaps_geojson?.coordinates}
        vehicles={now.map((p, i) => ({ id: team.drones[i].callsign, lat: p.a, lon: p.b, color: TEAM_COLORS[i % 10], note: `${Math.round(p.z)} m` }))} />}
      <PlaybackBar play={play} duration={team.duration_s} speeds={[1, 5, 10, 30, 60]} />
      <div className="px-2 pb-2 text-[12px] text-muted">
        {gap !== null ? <>Closest pair at a similar height now: <b className="tabular-nums text-ink">{gap.toFixed(0)} m</b> (at least {team.sep_h_m} m required)</>
          : <>All drones are separated by height or on the ground.</>}
      </div>
      <Table>
        <thead><tr><Th>Drone</Th><Th>Height now</Th><Th>Lanes</Th><Th>Distance</Th><Th>In the air</Th><Th>Lands at</Th><Th>Battery used</Th></tr></thead>
        <tbody>
          {team.drones.map((d, i) => (
            <tr key={d.aircraft_id}>
              <Td><span className="flex items-center gap-1.5 font-medium"><span className="inline-block size-2.5 rounded-full" style={{ background: TEAM_COLORS[i % 10] }} />{d.callsign}</span></Td>
              <Td className="tabular-nums">{now[i].z ? `${Math.round(now[i].z)} m` : "on the ground"}</Td>
              <Td className="tabular-nums">{d.lanes.length || "none"}</Td><Td className="tabular-nums">{(d.distance_m / 1000).toFixed(2)} km</Td>
              <Td className="tabular-nums">{d.airborne_min} min</Td><Td className="tabular-nums">{d.finish_min} min</Td><Td className="tabular-nums">{d.battery_used_pct}%</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}

export function TeamPlanner({ m, cfg, feats, onPlanned }: { m: MissionDetail; cfg?: MapConfig; feats?: MapData; onPlanned: (routeId: string) => void }) {
  const fleet = useQuery({ queryKey: ["aircraft"], queryFn: () => api.get<Aircraft[]>("/aircraft") });
  const usable = (fleet.data ?? []).filter((a) => a.airframe !== "fixed_wing");
  const [extra, setExtra] = useState<string[] | null>(null);
  const others = usable.filter((a) => a.id !== m.aircraft.id);
  const own = usable.some((a) => a.id === m.aircraft.id);
  const picked = [m.aircraft.id, ...(extra ?? others.slice(0, 1).map((a) => a.id))];
  const solver = useSolverJob<{ route_id: string; feasible: boolean }>(`/missions/${m.id}/team-plan`);
  const told = useRef<unknown>(null);
  const { finished, job } = solver;
  useEffect(() => {
    if (!finished || !job?.result || told.current === job.result) return;
    told.current = job.result;
    toast.success("Team plan ready — check it, then select it to use it");
    onPlanned(job.result.route_id);
  }, [finished, job, onPlanned]);

  const pic = solverPicture(solver.events);
  const grid = solver.events.find((e) => e.kind === "grid");
  const color = (id: string) => TEAM_COLORS[Math.max(0, picked.findIndex((p) => fleet.data?.find((a) => a.id === p)?.callsign === id)) % 10];
  const lanes = Object.values((grid?.lanes ?? {}) as Record<string, number[][]>);
  const watching = !!job && !(finished && job.result);
  return (
    <Card title="Plan with several drones" subtitle="Splits the area between 2 to 6 drones and times their paths so that they stay apart" actions={<SimBadge />}>
      {!own ? <p className="text-sm text-muted">{m.aircraft.callsign} can&apos;t hover, so it can&apos;t join a team. Choose a multirotor or VTOL aircraft for this mission.</p> : <>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2" role="group" aria-label="Drones in the team">
          {usable.filter((a) => a.id === m.aircraft.id).concat(others).map((a) => {
            const on = picked.includes(a.id);
            return (
              <label key={a.id} className="flex items-center gap-1.5 text-[12.5px]">
                <input type="checkbox" className="accent-[#22d3ee]" checked={on} disabled={solver.busy || a.id === m.aircraft.id || (!on && picked.length >= 6)}
                  onChange={() => setExtra(on ? picked.slice(1).filter((x) => x !== a.id) : [...picked.slice(1), a.id])} />
                {a.callsign}{a.id === m.aircraft.id && <span className="text-faint">(mission aircraft)</span>}
              </label>
            );
          })}
          <Button variant="primary" size="sm" disabled={picked.length < 2} loading={solver.busy} onClick={() => solver.start({ aircraft_ids: picked })}>
            <Users className="size-3.5" /> Plan {picked.length} drones
          </Button>
        </div>
        {!others.length && fleet.data && <p className="mt-2 text-sm text-muted">Your organization has no second drone that can hover.</p>}
      </>}
      {watching && (
        <div className="mt-3 grid gap-3 xl:grid-cols-[1.35fr_1fr]">
          {cfg && <OpsMap config={cfg} data={feats} height={360} layers={LAYERS} focusPolygon={m.area.boundary.coordinates[0]}
            routes={[
              ...lanes.map((l, i) => ({ id: `lane-${i}`, coords: [swap(l)], color: "#8da3bc", dashed: true, weight: 1 })),
              ...[...pic.paths].map(([id, p]) => ({ id: `p-${id}`, coords: [swap(p)], color: color(id), label: id })),
            ]}
            dots={pic.seen.map(([lat, lon]) => ({ lat, lon }))} dotColor={pic.active ? color(pic.active) : undefined} />}
          <div className="space-y-2">
            <SolverLog events={solver.events} waiting={solver.busy && !solver.replaying} onSkip={solver.replaying ? solver.skip : undefined} />
            {finished && job.error && <Notice tone="bad">{job.error}</Notice>}
          </div>
        </div>
      )}
      <p className="mt-2 text-[11.5px] text-faint">Dots show where the planner is searching. A plan is only stored if a separate safety checker accepts it, and it still needs review and approval. <Badge>simulation only</Badge></p>
    </Card>
  );
}
