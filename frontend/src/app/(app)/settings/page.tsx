"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { z } from "zod";
import { Badge, Button, Card, ErrorState, Field, Input, KV, Modal, Notice, PageHeader, Skeleton, Table, Td, Th } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { titleCase } from "@/lib/format";

type Settings = Record<string, Record<string, number | boolean>>;
type View = {
  settings: Settings; can_edit: boolean; descriptions: Record<string, string>;
  integrations: { adapters: { key: string; label: string; simulated: boolean; mode: string; description: string }[]; storage_backend: string;
    llm: { provider: string; configured: boolean; note: string }; environment: string; simulator_enabled: boolean };
};

const LIMITS: Record<string, Record<string, [number, number]>> = {
  freshness: { delayed_factor: [1, 20], stale_factor: [1.5, 100], historical_after_hours: [1, 720], live_max_lag_s: [10, 3600] },
  duplicates: { time_window_min: [1, 1440], distance_m: [5, 5000], text_similarity: [0, 1] },
  change_detection: { diff_threshold: [5, 120], min_region_px: [20, 100000], significant_change_pct: [0.05, 50] },
  alerts: { sensor_zscore: [1.5, 10], rainfall_rate_mm_h: [1, 200], forecast_alert_score: [1, 100] },
  forecast: { stale_input_hours: [0.5, 168] },
  retention: { telemetry_days: [1, 3650], observations_days: [30, 3650], audit_days: [365, 3650] },
  map: { default_zoom: [3, 19] },
};

export default function SettingsPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings"], queryFn: () => api.get<View>("/settings") });
  const [draft, setDraft] = useState<Settings | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [retOpen, setRetOpen] = useState(false);
  useEffect(() => { if (q.data) setDraft(structuredClone(q.data.settings)); }, [q.data]);
  const save = useMutation({
    mutationFn: (body: Settings) => api.put("/settings", body),
    onSuccess: () => { toast.success("Settings saved and audited"); qc.invalidateQueries({ queryKey: ["settings"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data || !draft) return <Skeleton className="h-96" />;
  const editable = q.data.can_edit;

  const validate = (): boolean => {
    const errs: Record<string, string> = {};
    for (const [sec, fields] of Object.entries(LIMITS)) {
      for (const [k, [lo, hi]] of Object.entries(fields)) {
        const r = z.number().min(lo).max(hi).safeParse(Number(draft[sec]?.[k]));
        if (!r.success) errs[`${sec}.${k}`] = `Must be between ${lo} and ${hi}`;
      }
    }
    if (Number(draft.freshness.stale_factor) <= Number(draft.freshness.delayed_factor)) errs["freshness.stale_factor"] = "Must exceed delayed factor";
    setErrors(errs);
    return Object.keys(errs).length === 0;
  };
  const submit = () => {
    if (!validate()) { toast.error("Fix the highlighted fields"); return; }
    const body: Settings = {};
    for (const sec of [...Object.keys(LIMITS), "ai"]) {
      body[sec] = Object.fromEntries(Object.entries(draft[sec] ?? {}).map(([k, v]) => [k, typeof v === "boolean" ? v : Number(v)]));
    }
    save.mutate(body);
  };
  const set = (sec: string, k: string, v: number | boolean | string) => setDraft({ ...draft, [sec]: { ...draft[sec], [k]: v as number } });

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Configuration" title="Settings" subtitle="Thresholds, retention, map and integration configuration for this organisation. Changes are validated server-side and audited."
        actions={editable && <><Button variant="outline" onClick={() => setRetOpen(true)}>Retention preview…</Button><Button variant="primary" loading={save.isPending} onClick={submit}>Save settings</Button></>} />
      {!editable && <Notice tone="info">Read-only — changing settings requires the Administrator role.</Notice>}
      <div className="grid gap-4 lg:grid-cols-2">
        {Object.entries(LIMITS).map(([sec, fields]) => (
          <Card key={sec} title={titleCase(sec)} subtitle={q.data.descriptions[sec]}>
            <div className="grid gap-3 sm:grid-cols-2">
              {Object.keys(fields).map((k) => (
                <Field key={k} label={titleCase(k)} error={errors[`${sec}.${k}`]} hint={`${fields[k][0]} – ${fields[k][1]}`}>
                  <Input type="number" step="any" disabled={!editable} value={String(draft[sec]?.[k] ?? "")} onChange={(e) => set(sec, k, e.target.value)} aria-label={`${sec} ${k}`} />
                </Field>
              ))}
              {sec === "alerts" && <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" disabled={!editable} className="accent-[#22d3ee]" checked={!!draft.alerts.missing_observation_enabled} onChange={(e) => set("alerts", "missing_observation_enabled", e.target.checked)} /> Alert on missed scheduled observations</label>}
              {sec === "map" && <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" disabled={!editable} className="accent-[#22d3ee]" checked={!!draft.map.show_reference_tiles} onChange={(e) => set("map", "show_reference_tiles", e.target.checked)} /> Show OpenStreetMap reference tiles by default</label>}
            </div>
          </Card>
        ))}
        <Card title="AI integration" subtitle={q.data.descriptions.ai}>
          <div className="space-y-3 text-[13px]">
            <KV items={[["Provider (server env)", q.data.integrations.llm.provider], ["Configured", q.data.integrations.llm.configured ? "yes" : "no — rules-based assistant only"]]} />
            <label className="flex items-start gap-2"><input type="checkbox" disabled={!editable} className="mt-0.5 accent-[#22d3ee]" checked={!!draft.ai.allow_external_llm} onChange={(e) => set("ai", "allow_external_llm", e.target.checked)} />
              <span>Allow sending retrieved records to the configured external language model<br /><span className="text-[11.5px] text-muted">Off by default. Only enable with an approved data-processing agreement.</span></span></label>
            <p className="text-[11.5px] text-faint">{q.data.integrations.llm.note}</p>
          </div>
        </Card>
      </div>
      <Card title="Integrations & adapters" subtitle={`Environment: ${q.data.integrations.environment} · storage: ${q.data.integrations.storage_backend} · simulator: ${q.data.integrations.simulator_enabled ? "on" : "off"}`} bodyClassName="p-0">
        <Table><thead><tr><Th>Adapter</Th><Th>Mode</Th><Th>Data</Th><Th>Description</Th></tr></thead>
          <tbody>{q.data.integrations.adapters.map((a) => <tr key={a.key}><Td><div className="font-medium">{a.label}</div><span className="mono text-[11px] text-faint">{a.key}</span></Td><Td>{a.mode}</Td>
            <Td>{a.simulated ? <Badge tone="sim">mock / synthetic</Badge> : <Badge>user / provider</Badge>}</Td><Td className="text-[12px] text-muted">{a.description}</Td></tr>)}</tbody></Table>
        <div className="p-3"><Notice tone="info">Real provider integrations implement the same adapter contract and must be explicitly configured with credentials per organisation — see docs/ARCHITECTURE.md.</Notice></div>
      </Card>
      {retOpen && can("settings:manage") && <RetentionDialog onClose={() => setRetOpen(false)} />}
    </div>
  );
}

function RetentionDialog({ onClose }: { onClose: () => void }) {
  const q = useQuery({ queryKey: ["retention"], queryFn: () => api.get<{ policy: Record<string, number>; telemetry_to_delete: number; observations_to_archive: number; audit_records_past_retention: number; note: string }>("/settings/retention/preview") });
  const apply = useMutation({
    mutationFn: () => api.post("/settings/retention/apply"),
    onSuccess: () => { toast.success("Retention applied (audited)"); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Data retention — dry run"
      footer={<><Button variant="ghost" onClick={onClose}>Close</Button><Button variant="danger" loading={apply.isPending} disabled={!q.data} onClick={() => apply.mutate()}>Apply retention</Button></>}>
      {!q.data ? <Skeleton className="h-24" /> : (
        <div className="space-y-2 text-[13px]">
          <KV items={[["Policy", Object.entries(q.data.policy).map(([k, v]) => `${titleCase(k)}: ${v}`).join(" · ")],
            ["Telemetry rows to delete", q.data.telemetry_to_delete], ["Observations to archive", q.data.observations_to_archive],
            ["Audit records past retention", `${q.data.audit_records_past_retention} (reported only)`]]} />
          <Notice tone="warn">{q.data.note}</Notice>
        </div>
      )}
    </Modal>
  );
}
