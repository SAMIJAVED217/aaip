"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, FileText, Plus, RefreshCcw, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { AssistantPanel } from "@/components/domain/Assistant";
import { TeamPlanner, TeamRouteView, teamRoutes } from "@/components/domain/TeamPlan";
import { OpsMap } from "@/components/map/OpsMap";
import { DEFAULT_LAYERS, type MapConfig, type MapData } from "@/components/map/types";
import {
  Badge, Button, Card, ErrorState, Field, Id, Input, KV, LinkButton, Loading, Meter, Modal, Notice, PageHeader, SimBadge,
  StatusBadge, Table, Tabs, TabsContent, TabsList, TabsTrigger, Td, Textarea, Th,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, cn, fmtTime, titleCase } from "@/lib/format";
import { TEAM_COLORS } from "@/lib/team";
import type { Checklist, MissionDetail, Route, Simulation } from "@/lib/types";

const FLOW = ["Draft", "Awaiting Review", "Approved", "Simulated In Progress", "Completed", "Report Generated"];
const ROUTE_COLORS = ["#22d3ee", "#a78bfa", "#f5b544", "#34d399", "#f472b6"];

export default function MissionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["mission", id], queryFn: () => api.get<MissionDetail>(`/missions/${id}`), refetchInterval: 15_000 });
  const cfg = useQuery({ queryKey: ["map-config"], queryFn: () => api.get<MapConfig>("/map/config"), staleTime: Infinity });
  const feats = useQuery({ queryKey: ["map-features", "mission"], queryFn: () => api.get<MapData>("/map/features") });
  const [viewRoute, setViewRoute] = useState<string | null>(null);
  const [action, setAction] = useState<{ action: string; to_status: string } | null>(null);
  const [editOpen, setEditOpen] = useState(false);
  const m = q.data;
  const shown = m?.routes.find((r) => r.id === (viewRoute ?? m.selected_route_id)) ?? m?.routes[0];
  const team = m?.routes.find((r) => r.id === m.selected_route_id)?.metrics.team;

  const invalidate = () => { qc.invalidateQueries({ queryKey: ["mission", id] }); qc.invalidateQueries({ queryKey: ["missions"] }); };
  const teamPlanned = useCallback(async (routeId: string) => {
    await qc.invalidateQueries({ queryKey: ["mission", id] });
    setViewRoute(routeId);
  }, [qc, id]);
  const selectRoute = useMutation({
    mutationFn: (rid: string) => api.post(`/missions/${id}/routes/${rid}/select`),
    onSuccess: () => { toast.success("Route selected"); invalidate(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const recompute = useMutation({
    mutationFn: () => api.post(`/missions/${id}/routes/compute`),
    onSuccess: () => { toast.success("Routes recomputed with latest weather"); invalidate(); }, onError: (e) => toast.error(errorMessage(e)),
  });

  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!m) return <Loading />;
  const stepIdx = FLOW.indexOf(m.status);

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`Mission ${m.id}`} title={m.name}
        subtitle={<>{titleCase(m.objective_type)} · {m.area.name} · {team ? team.drones.map((d) => d.callsign).join(", ") : m.aircraft.callsign} · planned {fmtTime(m.planned_start)}</>}
        actions={<>
          <StatusBadge status={m.status} />
          {m.status === "Draft" && can("mission:edit") && <Button variant="outline" onClick={() => setEditOpen(true)}>Edit plan</Button>}
          {m.available_actions.map((a) => (
            <Button key={a.action} variant={["approve", "start_simulation", "submit", "complete"].includes(a.action) ? "primary" : a.action === "cancel" || a.action === "reject" ? "danger" : "outline"}
              disabled={!a.allowed} title={a.reason ?? undefined} onClick={() => setAction(a)}>
              {titleCase(a.action)}
            </Button>
          ))}
          {m.report_id && <LinkButton href={`/reports/${m.report_id}`}><FileText className="size-3.5" /> Report</LinkButton>}
        </>} />

      <ol className="flex flex-wrap items-center gap-1 text-[12px]" aria-label="Lifecycle">
        {FLOW.map((s, i) => (
          <li key={s} className="flex items-center gap-1">
            <span className={cn("flex items-center gap-1 rounded-full border px-2.5 py-0.5",
              m.status === "Cancelled" ? "border-line text-faint" : i < stepIdx ? "border-ok/40 text-ok" : i === stepIdx ? "border-accent bg-accent/15 text-ink" : "border-line text-faint")}>
              {i < stepIdx ? <CheckCircle2 className="size-3" /> : <Circle className="size-3" />}{s}
            </span>
            {i < FLOW.length - 1 && <span className="text-faint">→</span>}
          </li>
        ))}
        {m.status === "Cancelled" && <Badge tone="bad">Cancelled</Badge>}
      </ol>
      <Notice tone="sim">{m.disclaimer}</Notice>
      {m.review_note && <Notice tone="info">Reviewer note: {m.review_note}</Notice>}

      <Tabs defaultValue={m.status === "Simulated In Progress" ? "simulation" : "routes"}>
        <TabsList>
          <TabsTrigger value="routes">Routes & coverage</TabsTrigger>
          <TabsTrigger value="checklist">Safety & contingency checklists</TabsTrigger>
          <TabsTrigger value="simulation">Simulation</TabsTrigger>
          <TabsTrigger value="assistant">Assistant</TabsTrigger>
          <TabsTrigger value="details">Details & audit</TabsTrigger>
        </TabsList>

        <TabsContent value="routes" className="space-y-4">
          <div className="grid gap-4 xl:grid-cols-[1.35fr_1fr]">
            {shown?.metrics.team ? <TeamRouteView key={shown.id} m={m} route={shown} cfg={cfg.data} feats={feats.data} /> : <Card title={shown ? `Map — ${shown.name}` : "Map"} subtitle="Amber = coverage gaps · red = restricted zones · dashed = transit legs" bodyClassName="p-1.5" className="min-w-0">
              {cfg.data && (
                <OpsMap config={cfg.data} data={feats.data} height={460}
                  layers={{ ...DEFAULT_LAYERS, observations: false, events: false, sources: false, weather: false, missionRoutes: false, sectors: true, drones: false }}
                  focusPolygon={m.area.boundary.coordinates[0]}
                  routes={shown ? [{ id: shown.id, coords: shown.path.coordinates, color: "#22d3ee", label: shown.name }] : []}
                  gaps={shown?.metrics.gaps_geojson?.coordinates} />
              )}
            </Card>}
            <Card title="Why this route?" subtitle={shown?.recommended ? "Recommended by the simulator" : shown?.metrics.team ? "Planned for a team; battery is that of the drone using most" : undefined}>
              {shown ? <RouteExplain r={shown} /> : <p className="text-sm text-muted">No routes computed.</p>}
            </Card>
          </div>
          {m.status === "Draft" && can("mission:edit") && <TeamPlanner m={m} cfg={cfg.data} feats={feats.data} onPlanned={teamPlanned} />}
          <Card title="Candidate route comparison (simulated)" bodyClassName="p-0" className="scroll-mt-20" subtitle={`Weather used: ${
            m.weather_used?.source_name ? `${m.weather_used.source_name} · wind ${m.weather_used.wind_speed_mps} m/s from ${m.weather_used.wind_from_deg}° · ${m.weather_used.age_label} old` : "MISSING — calm air assumed"}`}
            actions={m.status === "Draft" && can("mission:edit") && (
              <Button size="sm" onClick={() => recompute.mutate()} loading={recompute.isPending}><RefreshCcw className="size-3" /> Recompute</Button>)}>
            <div id="routes" />
            <Table>
              <thead><tr><Th>Route</Th><Th>Distance</Th><Th>Duration (wind band)</Th><Th>Battery used (band)</Th><Th>Reserve</Th><Th>Coverage</Th><Th>Gaps</Th><Th>Feasible</Th><Th /></tr></thead>
              <tbody>
                {m.routes.map((r, i) => (
                  <tr key={r.id} className={cn("cursor-pointer hover:bg-panel-2", shown?.id === r.id && "bg-panel-2")} onClick={() => setViewRoute(r.id)}>
                    <Td>
                      <div className="flex items-center gap-1.5 font-medium"><span className="inline-block size-2.5 rounded-full" style={{ background: ROUTE_COLORS[i % 5] }} />{r.name}</div>
                      <div className="mt-0.5 flex gap-1">{r.recommended && <Badge tone="accent">recommended</Badge>}{m.selected_route_id === r.id && <Badge tone="ok">selected</Badge>}</div>
                    </Td>
                    {r.metrics.distance_m == null ? <Td colSpan={6} className="text-muted">Can&apos;t be flown here: {r.metrics.error ?? "no estimate available"}</Td> : <>
                    <Td className="tabular-nums">{(r.metrics.distance_m / 1000).toFixed(2)} km</Td>
                    <Td className="tabular-nums">{r.metrics.duration_min} min {r.metrics.duration_range_min && <span className="text-faint">({r.metrics.duration_range_min[0]}–{r.metrics.duration_range_min[1]})</span>}</Td>
                    <Td className="tabular-nums">{r.metrics.battery_used_pct}% {r.metrics.battery_range_pct && <span className="text-faint">({r.metrics.battery_range_pct[0]}–{r.metrics.battery_range_pct[1]})</span>}</Td>
                    <Td>{r.metrics.reserve_ok ? <Badge tone="ok">{r.metrics.battery_remaining_pct}% left</Badge> : <Badge tone="bad">below {r.metrics.reserve_required_pct}%</Badge>}</Td>
                    <Td className="tabular-nums">{r.metrics.coverage_pct}% {!r.metrics.coverage_ok && <Badge tone="warn">&lt; {r.metrics.required_coverage_pct}%</Badge>}</Td>
                    <Td className="tabular-nums">{r.metrics.gap_count} · {r.metrics.gap_area_m2} m²</Td></>}
                    <Td>{r.feasible ? <Badge tone="ok">yes</Badge> : <Badge tone="bad" title={r.warnings.join("\n")}>no</Badge>}</Td>
                    <Td>{m.status === "Draft" && can("mission:edit") && m.selected_route_id !== r.id && (
                      <Button size="sm" variant="outline" disabled={!r.feasible} onClick={(e) => { e.stopPropagation(); selectRoute.mutate(r.id); }}>Select</Button>)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>
        </TabsContent>

        <TabsContent value="checklist"><ChecklistEditor m={m} onSaved={invalidate} /></TabsContent>
        <TabsContent value="simulation"><SimulationView m={m} cfg={cfg.data} feats={feats.data} /></TabsContent>
        <TabsContent value="assistant"><AssistantPanel missionId={m.id} /></TabsContent>
        <TabsContent value="details">
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Plan details">
              <KV items={[
                ["Objective", m.objective], ["Description", m.description || "—"], ["Area", m.area.name],
                ["Aircraft", `${m.aircraft.callsign} — ${m.aircraft.name}`],
                ["Constraints", Object.entries(m.constraints).map(([k, v]) => `${titleCase(k)}: ${v}`).join(" · ")],
                ["Required coverage", `${m.required_coverage_pct}%`], ["Created by", m.names.created_by ?? "—"],
                ["Reviewer", m.names.reviewer ?? "—"], ["Approved by", m.names.approved_by ? `${m.names.approved_by} (${fmtTime(m.approved_at)})` : "—"],
              ]} />
            </Card>
            <Card title="Audit trail" bodyClassName="p-0">
              <ul className="divide-y divide-line text-[12.5px]">
                {m.history.map((h, i) => (
                  <li key={i} className="px-3.5 py-2"><div>{h.summary}</div><div className="text-[11px] text-faint">{h.actor.split(" <")[0]} · {fmtTime(h.at)}</div></li>
                ))}
              </ul>
            </Card>
            {m.summary && Object.keys(m.summary).length > 0 && (
              <Card title="Post-mission summary (simulation)" className="xl:col-span-2">
                <pre className="mono overflow-x-auto whitespace-pre-wrap text-[11.5px] text-muted">{JSON.stringify(m.summary, null, 2)}</pre>
              </Card>
            )}
          </div>
        </TabsContent>
      </Tabs>

      {action && <TransitionDialog m={m} action={action} onClose={() => setAction(null)} onDone={(to) => {
        invalidate();
        if (to === "Completed") toast.info("Simulation complete — generate a report from the Details tab or the assistant");
      }} />}
      {editOpen && <EditPlan m={m} onClose={() => setEditOpen(false)} onSaved={invalidate} />}
    </div>
  );
}

function RouteExplain({ r }: { r: Route }) {
  return (
    <div className="space-y-3 text-[12.5px]">
      {r.metrics.recommendation_reason && <p className="text-ink">{r.metrics.recommendation_reason}</p>}
      <KV items={[
        ["Hard checks", Object.entries(r.metrics.checks).map(([k, ok]) => `${ok ? "✓" : "✗"} ${k}`).join("  ")],
        ["Swath / spacing", `${r.metrics.swath_m} m / ${r.metrics.lane_spacing_m} m at ${r.metrics.altitude_m} m AGL`],
        ["Lanes / turns", `${r.metrics.survey_lanes} / ${r.metrics.turns}`],
        ["Min ground speed", `${r.metrics.min_groundspeed_mps} m/s (max crosswind ${r.metrics.max_crosswind_mps} m/s)`],
        ...(r.metrics.team ? [["Separation", `at least ${r.metrics.team.sep_h_m} m sideways or ${r.metrics.team.sep_v_m} m in height${r.metrics.team.min_separation_m ? `; closest ${r.metrics.team.min_separation_m} m at a similar height` : ""}`] as [string, string]] : []),
        ...(r.metrics.per_aircraft ? [["Per aircraft", r.metrics.per_aircraft.map((p, i) => `#${i + 1}: ${p.lanes} lanes, ${p.duration_min} min, ${p.battery_used_pct}%`).join(" · ")] as [string, string]] : []),
      ]} />
      {r.warnings.length > 0 && <div className="space-y-1">{r.warnings.map((w, i) => <Notice key={i} tone="warn">{w}</Notice>)}</div>}
      <details open><summary className="cursor-pointer text-[12px] font-semibold text-muted">Method & assumptions ({r.assumptions.length})</summary>
        <ul className="ml-4 mt-1 list-disc space-y-0.5 text-muted">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></details>
    </div>
  );
}

function TransitionDialog({ m, action, onClose, onDone }: { m: MissionDetail; action: { action: string; to_status: string }; onClose: () => void; onDone: (to: string) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const needsNote = ["reject", "cancel"].includes(action.action);
  const go = async () => {
    setBusy(true);
    try {
      await api.post(`/missions/${m.id}/transition`, { action: action.action, note });
      toast.success(`${titleCase(action.action)}: ${m.id} → ${action.to_status}`);
      onDone(action.to_status);
      onClose();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const sel = m.routes.find((r) => r.id === m.selected_route_id);
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`${titleCase(action.action)} ${m.id}?`} description={`Status will change: ${m.status} → ${action.to_status}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} disabled={needsNote && note.trim().length < 5} onClick={go}>Confirm</Button></>}>
      <div className="space-y-3">
        {action.action === "approve" && sel && <Notice tone="info">Approving the simulated plan “{sel.name}”: {sel.metrics.duration_min} min, {sel.metrics.battery_used_pct}% battery, {sel.metrics.coverage_pct}% coverage. Approval does not make it flight-ready — operators must validate against aircraft documentation and regulations.</Notice>}
        {action.action === "start_simulation" && <Notice tone="sim">Starts a time-accelerated replay of the route (30×). No command is sent to any aircraft.</Notice>}
        <Field label={needsNote ? "Reason (required)" : "Note (optional)"}><Textarea value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <p className="text-[11.5px] text-muted">Recorded in the audit log with your name and time.</p>
      </div>
    </Modal>
  );
}

function ChecklistEditor({ m, onSaved }: { m: MissionDetail; onSaved: () => void }) {
  const { can } = useAuth();
  const [cl, setCl] = useState<Checklist>(m.checklist);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (!dirty) setCl(m.checklist); }, [m.checklist, dirty]);
  const editable = (can("mission:edit") || can("mission:simulate")) && !["Cancelled", "Report Generated"].includes(m.status);
  const save = useMutation({
    mutationFn: () => api.put<Checklist>(`/missions/${m.id}/checklist`, { sections: cl.sections }),
    onSuccess: () => { toast.success("Checklist saved"); setDirty(false); onSaved(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const regen = useMutation({
    mutationFn: () => api.post<Checklist>(`/missions/${m.id}/checklist/regenerate`),
    onSuccess: (c) => { setCl(c); setDirty(false); toast.success("Regenerated from current data"); onSaved(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const update = (si: number, ii: number, patch: Partial<Checklist["sections"][0]["items"][0]>) => {
    setDirty(true);
    setCl((c) => ({ ...c, sections: c.sections.map((s, i) => i !== si ? s : { ...s, items: s.items.map((it, j) => j !== ii ? it : { ...it, ...patch }) }) }));
  };
  const total = cl.sections.reduce((n, s) => n + s.items.length, 0);
  const done = cl.sections.reduce((n, s) => n + s.items.filter((i) => i.checked).length, 0);
  return (
    <div className="space-y-3">
      <Notice tone="warn"><b>{cl.banner}</b></Notice>
      <div className="flex flex-wrap items-center gap-3">
        <Meter value={done} max={total || 1} className="w-48" tone={done === total ? "ok" : "accent"} />
        <span className="text-[12.5px] text-muted">{done}/{total} items checked {cl.edited_by && `· last edited by ${cl.edited_by} ${ago(cl.edited_at)}`}</span>
        {editable && <>
          <Button size="sm" variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>Save checklist</Button>
          {can("mission:edit") && <Button size="sm" variant="outline" loading={regen.isPending} onClick={() => regen.mutate()}>Regenerate from data</Button>}
        </>}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        {cl.sections.map((s, si) => (
          <Card key={s.key} title={s.title} subtitle={`${s.items.filter((i) => i.checked).length}/${s.items.length}`}
            actions={editable && <Button size="sm" variant="ghost" aria-label="Add item" onClick={() => { setDirty(true); setCl((c) => ({ ...c, sections: c.sections.map((x, i) => i === si ? { ...x, items: [...x.items, { text: "New item", checked: false }] } : x) })); }}><Plus className="size-3.5" /></Button>}>
            <ul className="space-y-1.5">
              {s.items.map((it, ii) => (
                <li key={ii} className="flex items-start gap-2">
                  <input type="checkbox" aria-label={it.text} disabled={!editable} checked={it.checked} onChange={(e) => update(si, ii, { checked: e.target.checked })} className="mt-1 accent-[#34d399]" />
                  {editable ? (
                    <input value={it.text} onChange={(e) => update(si, ii, { text: e.target.value })}
                      className={cn("flex-1 rounded border border-transparent bg-transparent px-1 text-[12.5px] hover:border-line focus:border-accent focus:outline-none", it.checked && "text-muted line-through")} />
                  ) : <span className={cn("flex-1 text-[12.5px]", it.checked && "text-muted line-through")}>{it.text}</span>}
                  {it.ref && <Id>{it.ref}</Id>}
                  {editable && <button aria-label="Remove item" className="text-faint hover:text-bad" onClick={() => { setDirty(true); setCl((c) => ({ ...c, sections: c.sections.map((x, i) => i === si ? { ...x, items: x.items.filter((_, j) => j !== ii) } : x) })); }}><Trash2 className="size-3.5" /></button>}
                </li>
              ))}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}

function SimulationView({ m, cfg, feats }: { m: MissionDetail; cfg?: MapConfig; feats?: MapData }) {
  const active = m.status === "Simulated In Progress";
  const sim = useQuery({ queryKey: ["simulation", m.id], queryFn: () => api.get<Simulation>(`/missions/${m.id}/simulation`), refetchInterval: active ? 2000 : false, initialData: m.simulation });
  const s = sim.data;
  const route = m.routes.find((r) => r.id === m.selected_route_id);
  const routes = useMemo(() => route?.metrics.team ? teamRoutes(route.metrics.team) : route ? [{ id: route.id, coords: route.path.coordinates, color: "#f472b6", label: route.name }] : [], [route]);
  return (
    <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
      <Card title="Simulated execution" subtitle={s?.label} bodyClassName="p-1.5" actions={<SimBadge />}>
        {cfg && <OpsMap config={cfg} data={feats} height={440} focusPolygon={m.area.boundary.coordinates[0]}
          layers={{ ...DEFAULT_LAYERS, observations: false, events: false, sources: false, weather: false, missionRoutes: false, drones: false }}
          routes={routes} vehicles={s?.drones?.map((d, i) => ({ id: d.callsign, ...d.position, color: TEAM_COLORS[i % 10], note: `${d.alt_m} m` }))}
          simPosition={s?.position && !s.drones ? { ...s.position, label: m.aircraft.callsign } : null} />}
      </Card>
      <Card title="Progress">
        {!route ? <p className="text-sm text-muted">Select and approve a route first.</p> : !s || (!s.active && s.progress === 0) ? (
          <p className="text-sm text-muted">Not started. Once approved, use “Start Simulation”. The replay runs at 30× real time.</p>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center gap-2"><Meter value={s.progress * 100} tone={s.finished ? "ok" : "accent"} className="flex-1" /><span className="tabular-nums text-sm">{Math.round(s.progress * 100)}%</span></div>
            <KV items={[["Simulated elapsed", `${s.elapsed_sim_min} / ${s.planned_min} min`], ["Speed-up", `${s.speedup}×`],
              ...(s.drones ? s.drones.map((d) => [d.callsign, `${d.finished ? "landed" : `${d.alt_m} m high`} · battery ${d.battery_pct}%`] as [string, string]) : [
                ["Simulated battery", `${s.battery_pct}%`], ["Position", s.position ? `${s.position.lat.toFixed(5)}, ${s.position.lon.toFixed(5)}` : "—"]] as [string, string][]),
              ["State", s.finished ? "Replay finished — mark as completed" : active ? "Replaying route" : m.status]]} />
            {s.finished && active && <Notice tone="ok">Simulation finished. Use “Complete” in the header to record completion and generate the post-mission summary.</Notice>}
          </div>
        )}
      </Card>
    </div>
  );
}

function EditPlan({ m, onClose, onSaved }: { m: MissionDetail; onClose: () => void; onSaved: () => void }) {
  const [c, setC] = useState({ ...m.constraints });
  const [cov, setCov] = useState(m.required_coverage_pct);
  const [name, setName] = useState(m.name);
  const save = useMutation({
    mutationFn: () => api.patch(`/missions/${m.id}`, {
      name, required_coverage_pct: Number(cov),
      constraints: { max_flight_minutes: Number(c.max_flight_minutes), battery_reserve_pct: Number(c.battery_reserve_pct), max_wind_mps: Number(c.max_wind_mps),
        altitude_m: Number(c.altitude_m), sidelap_pct: Number(c.sidelap_pct), no_precipitation: !!c.no_precipitation },
    }),
    onSuccess: () => { toast.success("Plan updated — routes recomputed"); onSaved(); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const fields: [keyof typeof c, string][] = [["max_flight_minutes", "Max flight (min)"], ["battery_reserve_pct", "Reserve (%)"], ["max_wind_mps", "Max wind (m/s)"], ["altitude_m", "Altitude (m)"], ["sidelap_pct", "Sidelap (%)"]];
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`Edit ${m.id}`} description="Saving recomputes all candidate routes."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save & recompute</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2"><Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field></div>
        {fields.map(([k, l]) => <Field key={k} label={l}><Input type="number" value={c[k] ?? ""} onChange={(e) => setC({ ...c, [k]: e.target.value as unknown as number })} /></Field>)}
        <Field label="Required coverage (%)"><Input type="number" value={cov} onChange={(e) => setCov(Number(e.target.value))} /></Field>
      </div>
    </Modal>
  );
}
