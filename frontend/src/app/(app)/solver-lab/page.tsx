"use client";

import { Play } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { PlaybackBar, SolverLog } from "@/components/domain/TeamPlayer";
import { LabScene, ObservedShare, type LabResult, type Scene } from "@/components/domain/LabScene";
import { Badge, Button, Card, EmptyState, Field, Input, KV, Notice, PageHeader, Select, SimBadge, Table, Td, Th } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { solverPicture, teamColor, usePlayback, useSolverJob } from "@/lib/team";

const LabScene3D = dynamic(() => import("@/components/domain/LabScene3D"), { ssr: false, loading: () => <div className="h-[min(62vh,560px)] min-h-72 rounded-md bg-[#1d2430]" /> });

const SCENARIOS = {
  observe: { label: "Flying cars: reach, observe, return", unit: "cars", hint: "All cars start from one base. They drive, fly over the gap, watch the ground from observation posts, and go home." },
  busy: { label: "Flying cars: busy crossroads", unit: "cars", hint: "Single-lane streets where cars meet. They can wait, drive round or fly over. Every planner follows the same rules here, so runs can be compared." },
  town: { label: "Flying cars: cross the town", unit: "cars", hint: "Crazyflie-size cars reach their goals. The two halves of the town are only joined by air." },
  site: { label: "Drones: survey a site", unit: "drones", hint: "Drones share the survey lanes of a site and fly round closed areas." },
  city: { label: "Drones: city deliveries", unit: "drones", hint: "Drones of three sizes fly from three hubs to customers and back, round buildings and no-fly zones that open and close." },
  crossing: { label: "Drones: crossing paths", unit: "drones", hint: "Drones swap places through the same airspace." },
} as const;
const METHODS = {
  sipp: "One by one (SIPP) — fast",
  ilp: "All at once (ILP) — cheapest plan, up to 8 cars",
  dtapp: "DTAPP-IICR — plan, then repair",
  pp: "Priority planning — one by one",
  independent: "No coordination — shows the conflicts",
} as const;
type Setup = { scenario: keyof typeof SCENARIOS; method: keyof typeof METHODS; drones: number; seed: number; energy_weight: number; rounds: number; zones: number };
type Run = { setup: Setup; result: LabResult };

/** The ILP decides every move of every car at once, so its size explodes; the other planners go one vehicle at a time. */
const limit = (s: Setup) => (s.method === "ilp" ? 8 : s.scenario === "city" ? 100 : 80);
const methodsFor = (s: Setup["scenario"]): Setup["method"][] =>
  s === "city" ? ["dtapp", "pp", "independent"] : s === "observe" ? ["sipp", "ilp", "dtapp"] : s === "busy" || s === "town" ? ["sipp", "ilp", "dtapp", "independent"] : s === "site" ? ["sipp", "dtapp", "independent"] : ["sipp", "independent"];
/** What the repair works on differs per mission. */
const REPAIRS: Partial<Record<Setup["scenario"], string>> = {
  busy: "Plans every car alone, then replans small groups that meet. A car may drive, wait or fly; one car per place, as for the ILP.",
  town: "Plans every car alone, then replans small groups that meet, weighing time against energy.",
  site: "Shares the lanes first, then replans drones that meet. A drone may also fly its lanes in the opposite order.",
  observe: "Plans each car's whole mission in one go: every stop and the way home. No car waits for the whole team.",
  city: "Plans every round trip alone, then replans small groups that meet.",
};
/** Shown beside a planner that the chosen mission can't use. */
const NEEDS: Record<Setup["method"], string> = {
  sipp: "not for city deliveries",
  ilp: "flying-car missions only",
  dtapp: "not for crossing paths",
  pp: "city deliveries only",
  independent: "not for reach, observe, return",
};
/** Toy cars use fractions of a watt-hour, delivery drones hundreds. */
const energy = (wh: number) => `${wh.toFixed(wh >= 100 ? 0 : 3)} Wh`;

export default function SolverLabPage() {
  const { can } = useAuth();
  const [view, setView] = useState<"3d" | "map">("3d");
  const [setup, setSetup] = useState<Setup>({ scenario: "observe", method: "sipp", drones: 6, seed: 1, energy_weight: 0.8, rounds: 2, zones: 2 });
  const [asked, setAsked] = useState<Setup>(setup);
  const [runs, setRuns] = useState<Run[]>([]);
  const solver = useSolverJob<LabResult>("/solver-lab");
  const { job, finished } = solver;
  const result = finished ? job?.result ?? null : null;
  const scene = solver.events.find((e) => e.kind === "scene")?.scene as Scene | undefined;
  const cars = setup.scenario === "town" || setup.scenario === "busy" || setup.scenario === "observe";
  const set = (p: Partial<Setup>) => setSetup((s) => {
    const next = { ...s, ...p };
    if (!methodsFor(next.scenario).includes(next.method)) next.method = methodsFor(next.scenario)[0];
    return { ...next, drones: Math.min(next.drones, limit(next)) };
  });
  const play = usePlayback(result?.duration_s ?? 1, cars ? 2 : setup.scenario === "city" ? 5 : 10);
  const { restart } = play;
  const noted = useRef<LabResult | null>(null);
  useEffect(() => {
    if (!result || noted.current === result) return;
    noted.current = result;
    setRuns((r) => [{ setup: asked, result }, ...r].slice(0, 12));
    restart();
  }, [result, asked, restart]);
  const pic = solverPicture(solver.events);
  const valid = Number.isInteger(setup.drones) && setup.drones >= 1 && setup.drones <= limit(setup) && Number.isInteger(setup.seed) && setup.seed >= 0 && setup.seed <= 9999;

  if (!can("mission:edit")) return <EmptyState title="Your role can't run the solver" hint="Ask an administrator for permission to edit missions." />;
  return (
    <div className="space-y-4">
      <PageHeader title="3D MAPF Solver" subtitle="Watch the multi-vehicle planners work, then play back the plan. Test problems only; nothing here is stored or sent to a vehicle." actions={<SimBadge />} />
      <div className="grid gap-4 xl:grid-cols-[320px_1fr]">
        <Card title="Test problem">
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); setAsked(setup); play.seek(0); solver.start(setup); }}>
            <Field label="Mission" htmlFor="lab-scenario" hint={SCENARIOS[setup.scenario].hint}>
              <Select id="lab-scenario" value={setup.scenario} onChange={(e) => set({ scenario: e.target.value as Setup["scenario"] })}>
                {Object.entries(SCENARIOS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </Select>
            </Field>
            <Field label="Planner" htmlFor="lab-method" hint={(setup.method === "dtapp" && REPAIRS[setup.scenario]) || "Greyed-out planners need a different mission"}>
              <Select id="lab-method" value={setup.method} onChange={(e) => set({ method: e.target.value as Setup["method"] })}>
                {(Object.keys(METHODS) as Setup["method"][]).map((k) => {
                  const fits = methodsFor(setup.scenario).includes(k);
                  return <option key={k} value={k} disabled={!fits}>{fits ? METHODS[k] : `${METHODS[k]} (${NEEDS[k]})`}</option>;
                })}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label={`Number of ${SCENARIOS[setup.scenario].unit}`} htmlFor="lab-n" hint={`1 to ${limit(setup)}${setup.method === "ilp" ? " with this planner" : ""}`}>
                <Input id="lab-n" type="number" min={1} max={limit(setup)} value={setup.drones} onChange={(e) => setSetup({ ...setup, drones: Number(e.target.value) })} />
              </Field>
              <Field label="Layout number" htmlFor="lab-seed" hint="Same number, same problem">
                <Input id="lab-seed" type="number" min={0} max={9999} value={setup.seed} onChange={(e) => setSetup({ ...setup, seed: Number(e.target.value) })} />
              </Field>
            </div>
            {setup.scenario === "observe" && (
              <Field label="Observation rounds" htmlFor="lab-rounds" hint="Each round, every car watches from a new post">
                <Select id="lab-rounds" value={setup.rounds} onChange={(e) => set({ rounds: Number(e.target.value) })}>{[1, 2, 3].map((r) => <option key={r}>{r}</option>)}</Select>
              </Field>
            )}
            {setup.scenario === "city" && (
              <Field label="No-fly zones" htmlFor="lab-zones" hint="Each is closed for part of the mission">
                <Select id="lab-zones" value={setup.zones} onChange={(e) => set({ zones: Number(e.target.value) })}>{[0, 1, 2, 3, 4].map((z) => <option key={z}>{z}</option>)}</Select>
              </Field>
            )}
            {cars && (
              <Field label={`Save energy or time: ${Math.round(setup.energy_weight * 100)}% energy`} htmlFor="lab-w" hint="High: drive where possible. Low: fly to save time.">
                <input id="lab-w" type="range" min={0} max={1} step={0.05} value={setup.energy_weight} className="w-full accent-[#22d3ee]" onChange={(e) => set({ energy_weight: Number(e.target.value) })} />
              </Field>
            )}
            <Button type="submit" variant="primary" className="w-full" disabled={!valid} loading={solver.busy}><Play className="size-3.5" /> Run the solver</Button>
          </form>
        </Card>
        <Card title={result ? "Simulation" : "Solver at work"} bodyClassName="p-2" className="min-w-0" actions={result && (result.check.ok ? <Badge tone="ok">checked: safe</Badge> : <Badge tone="bad">{result.check.conflicts} conflicts</Badge>)}>
          {!scene ? <EmptyState title="No run yet" hint="Choose a test problem and run the solver." /> : <>
            <div className="mb-2 flex gap-1.5" role="group" aria-label="View">
              {([["3d", "3D view"], ["map", "Flat map"]] as const).map(([k, name]) => <Button key={k} size="sm" variant={view === k ? "primary" : "ghost"} aria-pressed={view === k} onClick={() => setView(k)}>{name}</Button>)}
            </div>
            {view === "3d"
              ? <LabScene3D scene={scene} result={result} t={play.t} playing={play.playing} picture={pic} onUnsupported={() => setView("map")} />
              : <LabScene scene={scene} result={result} t={play.t} picture={pic} />}
            {result?.observe && <ObservedShare observe={result.observe} t={play.t} />}
            {result && <PlaybackBar play={play} duration={result.duration_s} speeds={[1, 2, 5, 10, 30]} />}
          </>}
          {finished && job?.error && <Notice tone="bad" className="mt-2">{job.error}</Notice>}
        </Card>
      </div>
      {job && (
        <div className="grid gap-4 xl:grid-cols-2">
          <Card title="What the solver did"><SolverLog events={solver.events} waiting={solver.busy && !solver.replaying} onSkip={solver.replaying ? solver.skip : undefined} /></Card>
          {result && <Card title="Result" bodyClassName="p-0">
            <div className="p-3.5"><KV items={[
              ["Mission time", `${result.duration_s.toFixed(1)} s`], ["Energy used", energy(result.energy_wh)],
              ["Planning time", `${result.solve_s} s`],
              ...(result.city ? [["Time of all drones together", `${result.city.total_time_s.toFixed(0)} s`] as [string, string]] : []),
              ...(result.city && result.city.first_conflicts !== null ? [["Conflicts repaired", `${result.city.first_conflicts} in ${result.city.repair_rounds} rounds`] as [string, string]] : []),
              ...(result.repair ? [["Conflicts repaired", `${result.repair.first_conflicts} in ${result.repair.rounds} rounds`] as [string, string]] : []),
              ["Closest approach", result.check.min_separation_m === null ? "—" : result.city ? `${Math.max(0, result.check.min_separation_m).toFixed(2)} m of free space between two drones` : `${result.check.min_separation_m.toFixed(2)} m sideways at a similar height`],
              ...(result.observe ? [["Ground observed", `${result.observe.coverage_pct}% from ${result.observe.posts.length} posts`] as [string, string]] : []),
              ...(result.proven_optimal != null ? [["Cheapest plan?", result.proven_optimal ? `Proven, with one car per place and clock steps of ${result.clock_step_s?.toFixed(2)} s` : "Not proven: the time limit was reached"] as [string, string]] : []),
            ]} /></div>
            <div className="max-h-96 overflow-y-auto"><Table>
              <thead><tr><Th>Vehicle</Th>{result.city && <Th>Size</Th>}{cars && <Th>Driving</Th>}<Th>Flying</Th><Th>Battery used</Th></tr></thead>
              <tbody>{result.drones.map((d, i) => (
                <tr key={d.id}><Td><span className="flex items-center gap-1.5"><span className="inline-block size-2.5 rounded-full" style={{ background: teamColor(i) }} />{d.id}</span></Td>
                  {result.city && <Td>{scene?.drones[i].kind}</Td>}{cars && <Td className="tabular-nums">{d.driving_s} s</Td>}<Td className="tabular-nums">{d.flying_s} s</Td><Td className="tabular-nums">{d.battery_used_pct}%</Td></tr>
              ))}</tbody>
            </Table></div>
          </Card>}
        </div>
      )}
      {runs.length > 0 && (
        <Card title="Compare your runs" subtitle="Kept until you leave this page" bodyClassName="p-0">
          <Table>
            <thead><tr><Th>Mission</Th><Th>Planner</Th><Th>Vehicles</Th><Th>Layout</Th><Th>Safe</Th><Th>Mission time</Th><Th>Energy</Th><Th>Observed</Th><Th>Planning time</Th></tr></thead>
            <tbody>{runs.map((r, i) => (
              <tr key={runs.length - i}><Td>{SCENARIOS[r.setup.scenario].label}</Td><Td>{METHODS[r.setup.method].split(" — ")[0]}</Td><Td className="tabular-nums">{r.setup.drones}</Td><Td className="tabular-nums">{r.setup.seed}</Td>
                <Td>{r.result.check.ok ? <Badge tone="ok">yes</Badge> : <Badge tone="bad">{r.result.check.conflicts} conflicts</Badge>}</Td>
                <Td className="tabular-nums">{r.result.duration_s.toFixed(1)} s</Td><Td className="tabular-nums">{energy(r.result.energy_wh)}</Td>
                <Td className="tabular-nums">{r.result.observe ? `${r.result.observe.coverage_pct}%` : "—"}</Td><Td className="tabular-nums">{r.result.solve_s} s</Td></tr>
            ))}</tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}
