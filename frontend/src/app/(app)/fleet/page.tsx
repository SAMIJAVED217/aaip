"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BatteryMedium, Plane, PlugZap, RefreshCcw } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";
import {
  Badge, Button, Card, ErrorState, Field, HealthBadge, Id, Input, InfoClassBadge, KV, Loading, Meter, Modal, PageHeader,
  SimBadge, Skeleton, StatusBadge, Table, Td, Textarea, Th,
} from "@/components/ui";
import { ConnectDevice, DevicePanel, type FrameInfo } from "@/components/domain/RealData";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtSeconds, fmtTime, titleCase } from "@/lib/format";
import type { Aircraft, Observation, Source } from "@/lib/types";

type FleetItem = Aircraft & {
  telemetry: { state: string; battery_pct: number; recorded_at: string; mission_id?: string; progress?: number; position: { lat: number; lon: number } | null } | null;
  telemetry_source: { id: string; name: string; health: Source["health"] } | null;
};
type SourceDetail = Source & {
  accepts_kinds: string[];
  latest_frame: FrameInfo | null;
  recent_readings: { recorded_at: string; ingested_at: string; kind: string; values: Record<string, unknown>; simulated: boolean }[];
  observations: Observation[];
  diagnostics: { last_error: string | null; last_attempt_at: string | null; config: Record<string, unknown> };
  audit: { action: string; summary: string; actor: string; at: string }[];
};

export default function FleetPage() {
  return <Suspense fallback={<Loading />}><Fleet /></Suspense>;
}

function Fleet() {
  const { can } = useAuth();
  const [connecting, setConnecting] = useState(false);
  const params = useSearchParams();
  const router = useRouter();
  const selected = params.get("source");
  const fleet = useQuery({ queryKey: ["fleet"], queryFn: () => api.get<FleetItem[]>("/fleet"), refetchInterval: 10_000 });
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources"), refetchInterval: 15_000 });
  const setSel = (id: string | null) => router.replace(id ? `/fleet?source=${id}` : "/fleet", { scroll: false });

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module A · Data sources" title="Drone & Sensor Fleet"
        subtitle="Registered aircraft profiles and every data source with connection status, freshness and diagnostics. Demo sources are simulated and labelled; connected devices and imported files are real data."
        actions={can("source:manage") && <Button variant="primary" onClick={() => setConnecting(true)}><PlugZap className="size-4" /> Connect real data</Button>} />
      {connecting && <ConnectDevice onClose={() => setConnecting(false)} />}

      <Card title="Aircraft (synthetic profiles)" subtitle="Telemetry positions come from the mission simulator — never from a real aircraft">
        {fleet.error ? <ErrorState error={fleet.error} /> : !fleet.data ? <Skeleton className="h-40" /> : (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {fleet.data.map((a) => {
              const flying = a.telemetry?.state?.startsWith("simulated_mission");
              return (
                <div key={a.id} className="rounded-lg border border-line bg-panel-2 p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <Plane className={flying ? "size-4 text-sim" : "size-4 text-accent"} />
                        <span className="mono text-[13px] font-semibold">{a.callsign}</span>
                        <Badge tone={flying ? "sim" : "muted"}>{titleCase(a.telemetry?.state ?? "no telemetry")}</Badge>
                      </div>
                      <div className="mt-0.5 text-[12.5px] text-muted">{a.name}</div>
                    </div>
                    {a.telemetry_source && <HealthBadge status={a.telemetry_source.health.status} reason={a.telemetry_source.health.reason} />}
                  </div>
                  <div className="mt-2.5 flex items-center gap-2 text-[12px]">
                    <BatteryMedium className="size-3.5 text-muted" />
                    <Meter value={a.telemetry?.battery_pct ?? 0} tone={(a.telemetry?.battery_pct ?? 0) < 30 ? "bad" : "ok"} className="flex-1" />
                    <span className="tabular-nums text-muted">{a.telemetry?.battery_pct ?? "—"}%</span>
                  </div>
                  {a.telemetry?.mission_id && (
                    <div className="mt-1 text-[12px] text-sim">On {a.telemetry.mission_id} · {Math.round((a.telemetry.progress ?? 0) * 100)}% (simulated)</div>
                  )}
                  <KV className="mt-2.5 text-[12px]" items={[
                    ["Airframe / role", `${titleCase(a.airframe)} · ${a.role}`],
                    ["Cruise / endurance", `${a.cruise_speed_mps} m/s · ${a.max_flight_time_min} min`],
                    ["Battery / max wind", `${a.battery_capacity_wh} Wh · ${a.max_wind_mps} m/s`],
                    ["Sensors", a.sensors.join(", ")],
                    ["Telemetry", a.telemetry ? `${ago(a.telemetry.recorded_at)} via ${a.telemetry_source?.name ?? "—"}` : "none"],
                  ]} />
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card title="Data-source registry" bodyClassName="p-0"
        subtitle="Status thresholds (delayed / stale) are configurable in Settings → Freshness">
        {sources.error ? <ErrorState error={sources.error} /> : !sources.data ? <Skeleton className="m-3 h-60" /> : (
          <Table>
            <thead><tr><Th>Source</Th><Th>Type</Th><Th>Status</Th><Th>Last success</Th><Th>Expected</Th><Th>Reliability</Th><Th>Config</Th><Th>Obs.</Th><Th>Diagnostics</Th></tr></thead>
            <tbody>
              {sources.data.map((s) => (
                <tr key={s.id} className={`cursor-pointer hover:bg-panel-2 ${selected === s.id ? "bg-panel-2" : ""}`} onClick={() => setSel(s.id)}>
                  <Td><div className="font-medium">{s.name}</div><Id>{s.id}</Id> {s.is_simulated ? <SimBadge className="ml-1" /> : s.adapter === "device_push" && <Badge tone="ok" className="ml-1">real</Badge>}</Td>
                  <Td className="text-muted">{s.source_type_label}</Td>
                  <Td><HealthBadge status={s.health.status} reason={s.health.reason} /></Td>
                  <Td className="whitespace-nowrap tabular-nums text-muted">{s.last_success_at ? ago(s.last_success_at) : "never"}</Td>
                  <Td className="text-muted">{s.expected_interval_s ? `every ${fmtSeconds(s.expected_interval_s)}` : "—"}</Td>
                  <Td className="text-muted">{s.reliability?.score != null ? `${Math.round(s.reliability.score * 100)}%` : "—"}<div className="text-[11px] text-faint">{s.reliability?.basis}</div></Td>
                  <Td><Badge tone={s.config_status === "configured" ? "ok" : "muted"}>{titleCase(s.config_status)}</Badge></Td>
                  <Td className="tabular-nums">{s.observation_count}</Td>
                  <Td className="max-w-[260px] text-[12px] text-muted">{s.last_error ? <span className="text-bad">{s.last_error}</span> : s.health.reason}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
      {selected && <SourceDrawer id={selected} onClose={() => setSel(null)} />}
    </div>
  );
}

function SourceDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["source", id], queryFn: () => api.get<SourceDetail>(`/sources/${id}`), refetchInterval: 5_000 });
  const [editOpen, setEditOpen] = useState(false);
  const poll = useMutation({
    mutationFn: () => api.post<{ result: { ok: boolean; error?: string; ingested?: number } }>(`/sources/${id}/poll`),
    onSuccess: (r) => {
      if (r.result.ok) toast.success(`Polled: ${r.result.ingested ?? 0} reading(s) ingested`);
      else toast.error(`Adapter error: ${r.result.error}`);
      qc.invalidateQueries({ queryKey: ["source", id] });
      qc.invalidateQueries({ queryKey: ["sources"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const toggle = useMutation({
    mutationFn: (status: "configured" | "disabled") => api.patch(`/sources/${id}`, { config_status: status }),
    onSuccess: () => { toast.success("Source updated"); qc.invalidateQueries({ queryKey: ["source", id] }); qc.invalidateQueries({ queryKey: ["sources"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const s = q.data;
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={s?.name ?? "Data source"} description={s ? `${s.id} · ${s.adapter_label}` : undefined} wide
      footer={s && can("source:manage") ? <>
        <Button variant="outline" onClick={() => setEditOpen(true)}>Edit</Button>
        {s.config_status === "configured" && <Button variant="outline" onClick={() => toggle.mutate("disabled")} loading={toggle.isPending}>Disable</Button>}
        {s.config_status === "disabled" && <Button variant="outline" onClick={() => toggle.mutate("configured")} loading={toggle.isPending}>Enable</Button>}
        {s.adapter !== "device_push" && <Button variant="primary" onClick={() => poll.mutate()} loading={poll.isPending} disabled={s.config_status !== "configured"}>
          <RefreshCcw className="size-3.5" /> Poll adapter now
        </Button>}
      </> : undefined}>
      {q.error ? <ErrorState error={q.error} /> : !s ? <Loading /> : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-1.5"><HealthBadge status={s.health.status} reason={s.health.reason} />{s.is_simulated && <SimBadge />}<Badge>{s.source_type_label}</Badge></div>
          {s.adapter === "device_push" && <DevicePanel source={s} kinds={s.accepts_kinds} frame={s.latest_frame} />}
          <KV items={[
            ["Status reason", s.health.reason], ["Adapter", `${s.adapter_label} — ${s.adapter_description ?? ""}`],
            ["Last success", s.last_success_at ? `${fmtTime(s.last_success_at)} (${ago(s.last_success_at)})` : "never"],
            ["Last attempt", s.diagnostics.last_attempt_at ? `${fmtTime(s.diagnostics.last_attempt_at)} (${ago(s.diagnostics.last_attempt_at)})` : "—"],
            ["Last error", s.diagnostics.last_error ?? "none"], ["Expected interval", s.expected_interval_s ? fmtSeconds(s.expected_interval_s) : "none (static / on demand)"],
            ["Reliability", `${s.reliability?.score != null ? Math.round(s.reliability.score * 100) + "% — " : ""}${s.reliability?.basis ?? ""}${s.reliability?.notes ? ` · ${s.reliability.notes}` : ""}`],
            ["Configuration", s.config_status === "not_configured" ? "Not configured — requires provider credentials and an approved data-sharing agreement" : titleCase(s.config_status)],
          ]} />
          <div>
            <h4 className="mb-1.5 text-[12px] font-semibold uppercase tracking-wide text-muted">Recent readings</h4>
            {s.recent_readings.length === 0 ? <p className="text-[12.5px] text-muted">No raw readings (this source produces observations or is static).</p> : (
              <Table className="max-h-56 overflow-y-auto">
                <thead><tr><Th>Recorded</Th><Th>Ingested</Th><Th>Kind</Th><Th>Values</Th></tr></thead>
                <tbody>{s.recent_readings.slice(0, 10).map((r, i) => (
                  <tr key={i}><Td className="whitespace-nowrap">{fmtTime(r.recorded_at)}</Td><Td className="whitespace-nowrap text-muted">{fmtTime(r.ingested_at)}</Td>
                    <Td>{r.kind}</Td><Td className="mono text-[11px] text-muted">{Object.entries(r.values).map(([k, v]) => `${k}=${String(v)}`).join(" ")}</Td></tr>
                ))}</tbody>
              </Table>
            )}
          </div>
          <div>
            <h4 className="mb-1.5 text-[12px] font-semibold uppercase tracking-wide text-muted">Observation history ({s.observations.length})</h4>
            <ul className="space-y-1 text-[12.5px]">
              {s.observations.slice(0, 12).map((o) => (
                <li key={o.id} className="flex flex-wrap items-center gap-1.5"><Id href={`/observations/${o.id}`}>{o.id}</Id>
                  <span className="text-muted">{fmtTime(o.observed_at)}</span><span>{o.title}</span><InfoClassBadge value={o.information_class} /><StatusBadge status={o.status} /></li>
              ))}
              {s.observations.length === 0 && <li className="text-muted">None</li>}
            </ul>
          </div>
          {s.audit.length > 0 && (
            <div>
              <h4 className="mb-1.5 text-[12px] font-semibold uppercase tracking-wide text-muted">Configuration history</h4>
              <ul className="space-y-0.5 text-[12px] text-muted">{s.audit.map((a, i) => <li key={i}>{fmtTime(a.at)} — {a.summary} ({a.actor.split(" <")[0]})</li>)}</ul>
            </div>
          )}
          {editOpen && <EditSource s={s} onClose={() => setEditOpen(false)} />}
        </div>
      )}
    </Modal>
  );
}

function EditSource({ s, onClose }: { s: SourceDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(s.name);
  const [interval, setInterval] = useState(String(s.expected_interval_s ?? ""));
  const [notes, setNotes] = useState(s.reliability?.notes ?? "");
  const save = useMutation({
    mutationFn: () => api.patch(`/sources/${s.id}`, {
      name, reliability_notes: notes, ...(s.expected_interval_s ? { expected_interval_s: Number(interval) } : {}),
    }),
    onSuccess: () => { toast.success("Saved"); qc.invalidateQueries({ queryKey: ["source", s.id] }); qc.invalidateQueries({ queryKey: ["sources"] }); onClose(); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`Edit ${s.id}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save</Button></>}>
      <div className="space-y-3">
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        {s.expected_interval_s && (
          <Field label="Expected update interval (seconds)" hint="10 s – 7 days. Drives delayed/stale classification.">
            <Input type="number" min={10} value={interval} onChange={(e) => setInterval(e.target.value)} />
          </Field>
        )}
        <Field label="Reliability notes"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
      </div>
    </Modal>
  );
}
