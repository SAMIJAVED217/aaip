"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Lock, RefreshCcw } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  Badge, Button, Card, ErrorState, Id, InfoClassBadge, KV, Loading, Notice, PageHeader, StatusBadge, Table, Td, Textarea, Th,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime, titleCase } from "@/lib/format";
import type { Report } from "@/lib/types";

/* eslint-disable @typescript-eslint/no-explicit-any */
type C = Record<string, any>;

export default function ReportPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["report", id], queryFn: () => api.get<Report & { content: C; evidence: { entity_type: string; entity_id: string; section: string }[] }>(`/reports/${id}`) });
  const [concl, setConcl] = useState("");
  useEffect(() => { if (q.data) setConcl(q.data.analyst_conclusions ?? ""); }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.patch(`/reports/${id}`, { analyst_conclusions: concl }),
    onSuccess: () => { toast.success("Conclusions saved"); qc.invalidateQueries({ queryKey: ["report", id] }); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const regen = useMutation({
    mutationFn: () => api.post(`/reports/${id}/regenerate`),
    onSuccess: () => { toast.success("Regenerated from current records"); qc.invalidateQueries({ queryKey: ["report", id] }); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const fin = useMutation({
    mutationFn: async () => { await api.patch(`/reports/${id}`, { analyst_conclusions: concl }); return api.post(`/reports/${id}/finalize`); },
    onSuccess: () => { toast.success("Report finalised — now immutable"); qc.invalidateQueries({ queryKey: ["report", id] }); qc.invalidateQueries({ queryKey: ["reports"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading />;
  const r = q.data;
  const c = r.content;
  const draft = r.status === "draft";
  const titles: Record<string, string> = c.meta?.section_titles ?? {};

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`Report ${r.id}`} title={r.title}
        subtitle={<>Generated {fmtTime(c.meta?.generated_at)} by {c.meta?.generated_by} · {r.evidence?.length ?? 0} provenance links · {c.meta?.builder_version}</>}
        actions={<>
          <StatusBadge status={r.status} />
          {draft && can("report:create") && <Button variant="outline" loading={regen.isPending} onClick={() => regen.mutate()}><RefreshCcw className="size-3.5" /> Regenerate</Button>}
          {can("report:export") && ["pdf", "csv", "json"].map((f) => (
            <a key={f} href={`/api/reports/${r.id}/export?format=${f}`} className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line-2 bg-panel-3 px-3 text-sm uppercase hover:bg-line-2" data-testid={`export-${f}`}>
              <Download className="size-3.5" /> {f}
            </a>
          ))}
        </>} />
      <Notice tone="sim">Fictional demonstration data. System-drafted sections are assembled from records; only section 11 is written by an analyst.</Notice>

      <Card title={titles.executive_summary ?? "executive_summary"}>
        <div className="mb-1 text-[11px] italic text-faint">{c.executive_summary?.label}</div>
        <ul className="ml-4 list-disc space-y-1 text-[13px]">{c.executive_summary?.points.map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={titles.scope ?? "scope"}><KV items={[["Area", c.scope?.area], ["Period", `${fmtTime(c.scope?.period_start)} → ${fmtTime(c.scope?.period_end)}`],
          ["Missions", c.scope?.missions?.map((m: C) => `${m.id} (${m.status})`).join(", ") || "none"]]} /></Card>
        <Card title={titles.geographic_context ?? "geographic_context"}>{c.geographic_context ? <KV items={[["Area", c.geographic_context.name], ["Description", c.geographic_context.description],
          ["Centroid", `${c.geographic_context.centroid.lat.toFixed(5)}, ${c.geographic_context.centroid.lon.toFixed(5)} (fictional, open ocean)`],
          ["Sectors", c.geographic_context.sectors.map((s: C) => s.name).join(", ")]]} /> : <p className="text-sm text-muted">All areas (no single area selected). The PDF includes a map snapshot when an area is selected.</p>}</Card>
      </div>
      <Card title={titles.key_observations ?? "key_observations"}>
        <Table><thead><tr><Th>ID</Th><Th>Observed</Th><Th>Title</Th><Th>Source</Th><Th>Class</Th><Th>Status</Th></tr></thead>
          <tbody>{c.key_observations?.map((o: C) => (
            <tr key={o.id}><Td><Id href={`/observations/${o.id}`}>{o.id}</Id></Td><Td className="whitespace-nowrap text-muted">{fmtTime(o.observed_at)}</Td><Td>{o.title}</Td>
              <Td className="text-muted">{o.source}</Td><Td><InfoClassBadge value={o.information_class} /></Td><Td><StatusBadge status={o.status} /></Td></tr>
          ))}</tbody></Table>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={titles.source_register ?? "source_register"}>
          <Table><thead><tr><Th>Source</Th><Th>Status at generation</Th><Th>Obs.</Th></tr></thead>
            <tbody>{c.source_register?.map((s: C) => <tr key={s.id}><Td>{s.name} {s.simulated && <Badge tone="sim">sim</Badge>}</Td><Td><StatusBadge status={s.status_at_generation} /> <span className="text-[11.5px] text-muted">{s.status_reason}</span></Td><Td>{s.observations_in_report}</Td></tr>)}</tbody></Table>
        </Card>
        <Card title={titles.timeline ?? "timeline"}>
          <ul className="max-h-80 space-y-1 overflow-y-auto text-[12.5px]">{c.timeline?.map((t: C, i: number) => (
            <li key={i} className="flex gap-2"><span className="w-28 shrink-0 text-muted">{fmtTime(t.time)}</span><Badge>{t.type}</Badge><span className="mono text-[11px] text-accent">{t.id}</span><span className="truncate">{t.title}</span></li>
          ))}</ul>
        </Card>
      </div>
      <Card title={titles.imagery ?? "imagery"}>
        <div className="space-y-3">{c.imagery?.length === 0 && <p className="text-sm text-muted">No comparisons in scope.</p>}
          {c.imagery?.map((im: C) => (
            <div key={im.id} className="grid gap-3 md:grid-cols-[220px_1fr]">
              {im.overlay_asset_id && <img src={`/api/assets/${im.overlay_asset_id}/thumb?v=2`} alt={im.title} className="rounded border border-line" />}
              <div><div className="text-[13px] font-medium"><Id href={`/insights/comparisons/${im.id}`}>{im.id}</Id> {im.title}</div>
                <div className="text-[12px] text-muted">{im.method} · {im.changed_pixel_pct}% changed</div>
                <ul className="mt-1 space-y-0.5 text-[12px]">{im.findings.map((f: C) => <li key={f.id}><span className="mono text-accent">{f.id}</span> {titleCase(f.origin)} · {f.machine_category && f.machine_category !== f.category ? `${titleCase(f.machine_category)} → ` : ""}{titleCase(f.category)} · <StatusBadge status={f.status} /></li>)}</ul></div>
            </div>
          ))}</div>
      </Card>
      <Card title={titles.forecasts ?? "forecasts"}>
        <div className="space-y-2 text-[12.5px]">{c.forecasts?.map((f: C) => (
          <div key={f.id}><b>{titleCase(f.risk_type)}</b> <span className="mono text-[11px] text-accent">{f.id}</span> — score {f.score.toFixed(0)} ({f.category}), band {f.band[0].toFixed(0)}–{f.band[1].toFixed(0)}, {f.horizon_hours} h. Missing: {f.missing_inputs.join(", ") || "none"}. Stale: {f.stale_inputs.join(", ") || "none"}.</div>
        ))}</div>
      </Card>
      <Card title={titles.confidence ?? "confidence"}><ul className="ml-4 list-disc space-y-1 text-[12.5px]">{c.confidence?.statements.map((s: string, i: number) => <li key={i}>{s}</li>)}</ul>
        <div className="mt-2 text-[12px] text-muted">{Object.entries(c.confidence?.information_classes ?? {}).map(([k, v]) => `${k}: ${v}`).join(" · ")}</div></Card>
      <Card title={titles.conflicts_missing ?? "conflicts_missing"}>
        <div className="space-y-3 text-[12.5px]">
          {c.conflicts_missing?.conflicts.map((cf: C) => (
            <div key={cf.event_id} className="rounded border border-bad/30 p-2.5"><div className="font-medium"><Id href={`/events/${cf.event_id}`}>{cf.event_id}</Id> {cf.title}</div>
              <div className="grid gap-2 md:grid-cols-2"><div><span className="text-ok">Supports:</span> {cf.supporting.map((o: C) => `${o.id} (${o.information_class})`).join(", ")}</div>
                <div><span className="text-bad">Contradicts:</span> {cf.contradicting.map((o: C) => `${o.id} (${o.information_class})`).join(", ")}</div></div>
              <div className="mt-1 italic text-muted">{cf.resolution}</div></div>
          ))}
          <KV items={[["Stale sources", c.conflicts_missing?.missing.stale_sources.join(", ") || "none"],
            ["Unobserved sectors (24 h)", c.conflicts_missing?.missing.unobserved_sectors_24h.map((s: C) => s.sector).join(", ") || "none"],
            ["Possible duplicates", c.conflicts_missing?.missing.possible_duplicates.map((d: C) => `${d.id}≈${d.duplicate_of}`).join(", ") || "none"]]} />
        </div>
      </Card>
      <Card title={titles.analyst_conclusions ?? "11. Analyst conclusions"} actions={!draft && <Badge tone="ok"><Lock className="size-3" /> final</Badge>}>
        {draft && can("report:create") ? (
          <div className="space-y-2">
            <Textarea value={concl} onChange={(e) => setConcl(e.target.value)} className="min-h-36" placeholder="Your assessment, citing record IDs. Distinguish facts from interpretations." aria-label="Analyst conclusions" />
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" loading={save.isPending} onClick={() => save.mutate()}>Save draft</Button>
              <Button variant="primary" loading={fin.isPending} disabled={concl.trim().length < 20} onClick={() => fin.mutate()}>Finalise report</Button>
              <span className="text-[11.5px] text-muted">Finalising requires ≥20 characters and makes the report immutable.</span>
            </div>
          </div>
        ) : <p className="whitespace-pre-wrap text-[13px]">{r.analyst_conclusions || "—"}</p>}
      </Card>
      <Card title={titles.recommended_steps ?? "recommended_steps"}><ul className="ml-4 list-disc space-y-1 text-[12.5px]">{c.recommended_steps?.map((s: C, i: number) => <li key={i}>{s.text} <span className="mono text-[10.5px] text-faint">[{s.basis}]</span></li>)}</ul></Card>
      <Card title={titles.appendix ?? "appendix"}>
        <Table><thead><tr><Th>ID</Th><Th>Source</Th><Th>Observed</Th><Th>Ingested</Th><Th>Status</Th></tr></thead>
          <tbody>{c.appendix?.map((a: C) => <tr key={a.id}><Td className="mono text-[11.5px]">{a.id}</Td><Td className="mono text-[11.5px]">{a.source_id}</Td><Td>{a.observed_at}</Td><Td className="text-muted">{a.ingested_at}</Td><Td>{a.status}</Td></tr>)}</tbody></Table>
      </Card>
    </div>
  );
}
