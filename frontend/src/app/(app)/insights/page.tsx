"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCompareArrows, Play } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Area as RArea, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import {
  Badge, Button, Card, EmptyState, ErrorState, Field, Id, Loading, Modal, Notice, PageHeader, Select, SeverityBadge, SimBadge,
  Skeleton, StatusBadge, Table, Tabs, TabsContent, TabsList, TabsTrigger, Td, Textarea, Th,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, cn, fmtTime, titleCase } from "@/lib/format";
import type { Alert, Area, Asset, Comparison, Forecast, Page } from "@/lib/types";

export default function InsightsPage() {
  return <Suspense fallback={<Loading />}><Insights /></Suspense>;
}

function Insights() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = params.get("tab") ?? "changes";
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module C · Predictive situational awareness" title="Predictive Insights"
        subtitle="Before/after change detection, transparent rule-based risk indicators with explicit uncertainty, and the alerts they raise. Predictions are never presented as verified facts."
        actions={<SimBadge />} />
      <Tabs value={tab} onValueChange={(v) => router.replace(`/insights?tab=${v}`, { scroll: false })}>
        <TabsList>
          <TabsTrigger value="changes">Change detection</TabsTrigger>
          <TabsTrigger value="forecasts">Risk indicators</TabsTrigger>
          <TabsTrigger value="alerts">Analysis alerts</TabsTrigger>
        </TabsList>
        <TabsContent value="changes"><Changes /></TabsContent>
        <TabsContent value="forecasts"><Forecasts /></TabsContent>
        <TabsContent value="alerts"><AnalysisAlerts /></TabsContent>
      </Tabs>
    </div>
  );
}

function Changes() {
  const { can } = useAuth();
  const router = useRouter();
  const q = useQuery({ queryKey: ["comparisons"], queryFn: () => api.get<Comparison[]>("/comparisons") });
  const assets = useQuery({ queryKey: ["assets", "all"], queryFn: () => api.get<Asset[]>("/assets") });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const run = useMutation({
    mutationFn: () => api.post<Comparison>("/comparisons", { before_asset_id: before, after_asset_id: after }),
    onSuccess: (c) => { toast.success(`Comparison ${c.id}: ${c.stats.changed_pixel_pct}% changed`); router.push(`/insights/comparisons/${c.id}`); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const thumb = (id: string) => assets.data?.find((a) => a.id === id);
  const areaName = (id: string | null) => areas.data?.find((a) => a.id === id)?.name.split("—")[0].trim() ?? "—";
  const sorted = (assets.data ?? []).slice().sort((a, b) => (a.area_id ?? "").localeCompare(b.area_id ?? "") || (a.captured_at ?? "").localeCompare(b.captured_at ?? ""));
  return (
    <div className="space-y-4">
      {can("analysis:run") && (
        <Card title="Compare two images" subtitle="OpenCV pipeline: co-registration → radiometric normalisation → Lab difference → regions → heuristic category suggestions">
          <div className="grid items-end gap-3 md:grid-cols-[1fr_1fr_auto]">
            <Field label="Before"><Select aria-label="Before image" value={before} onChange={(e) => setBefore(e.target.value)}><option value="">Select…</option>{sorted.map((a) => <option key={a.id} value={a.id}>{areaName(a.area_id)} · {fmtTime(a.captured_at)} · {a.title}</option>)}</Select></Field>
            <Field label="After"><Select aria-label="After image" value={after} onChange={(e) => setAfter(e.target.value)}><option value="">Select…</option>{sorted.map((a) => <option key={a.id} value={a.id}>{areaName(a.area_id)} · {fmtTime(a.captured_at)} · {a.title}</option>)}</Select></Field>
            <Button variant="primary" disabled={!before || !after || before === after} loading={run.isPending} onClick={() => run.mutate()}><GitCompareArrows className="size-4" /> Run comparison</Button>
          </div>
          {before && after && thumb(before)?.area_id !== thumb(after)?.area_id && <Notice className="mt-2" tone="warn">These images cover different areas — expect meaningless differences.</Notice>}
        </Card>
      )}
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <Skeleton className="h-48" /> : q.data.length === 0 ? <EmptyState title="No comparisons yet" /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {q.data.map((c) => (
            <Link key={c.id} href={`/insights/comparisons/${c.id}`} className="overflow-hidden rounded-lg border border-line bg-panel hover:border-accent/60">
              <div className="grid grid-cols-2">
                <img src={`/api/assets/${c.before_asset_id}/thumb?v=2`} alt="before" className="aspect-[4/3] w-full object-cover" />
                <img src={c.overlay_asset_id ? `/api/assets/${c.overlay_asset_id}/thumb?v=2` : `/api/assets/${c.after_asset_id}/thumb?v=2`} alt="after" className="aspect-[4/3] w-full object-cover" />
              </div>
              <div className="space-y-1 p-3">
                <div className="flex items-center justify-between gap-2"><Id>{c.id}</Id><StatusBadge status={c.status} /></div>
                <div className="text-[13px] font-medium">{c.title}</div>
                <div className="text-[12px] text-muted">{c.stats.changed_pixel_pct}% changed · {c.finding_count} finding(s) · <span className={cn(c.pending_count ? "text-warn" : "text-ok")}>{c.pending_count} awaiting review</span></div>
                <div className="text-[11px] text-faint">{areaName(c.area_id)} · {ago(c.created_at)}</div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

function Forecasts() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["forecasts"], queryFn: () => api.get<Forecast[]>("/forecasts"), refetchInterval: 60_000 });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const rules = useQuery({ queryKey: ["forecast-rules"], queryFn: () => api.get<Record<string, unknown>>("/forecasts/rules") });
  const run = useMutation({
    mutationFn: (f: { area_id: string; risk_type: string }) => api.post<Forecast>("/forecasts/run", f),
    onSuccess: (f) => { toast.success(`${titleCase(f.risk_type)} recalculated: ${f.score.toFixed(0)} (${f.category})`); qc.invalidateQueries({ queryKey: ["forecasts"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const [reviewing, setReviewing] = useState<Forecast | null>(null);
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <Skeleton className="h-96" />;
  const areaName = (id: string) => areas.data?.find((a) => a.id === id)?.name ?? id;
  return (
    <div className="space-y-4">
      <Notice tone="info">Indicators are weighted sums of documented rules. The band shows the range of possible scores if missing inputs took any value and stale inputs were off by ±0.3 — it is <b>not</b> a statistical confidence interval, and no predictive accuracy is claimed.</Notice>
      {q.data.map((f) => (
        <Card key={f.id} title={<span>{titleCase(f.risk_type)} indicator — {areaName(f.area_id)}</span>}
          subtitle={<><Id>{f.id}</Id> · {f.rule_version} · {f.horizon_hours} h horizon · generated {ago(f.generated_at)} · {f.review_status}</>}
          actions={<>
            {can("analysis:run") && <Button size="sm" variant="outline" loading={run.isPending} onClick={() => run.mutate({ area_id: f.area_id, risk_type: f.risk_type })}><Play className="size-3" /> Recalculate</Button>}
            {can("observation:review") && <Button size="sm" variant="ghost" onClick={() => setReviewing(f)}>Mark reviewed</Button>}
          </>}>
          <div className="grid gap-4 xl:grid-cols-[280px_1fr_1fr]">
            <div className="space-y-3">
              <ScoreGauge f={f} />
              {f.history && f.history.length > 1 && (
                <div className="h-28">
                  <ResponsiveContainer>
                    <ComposedChart data={f.history.map((h) => ({ t: fmtTime(h.at, false), score: h.score, band: [h.band_low, h.band_high] }))}>
                      <CartesianGrid stroke="#1b3252" strokeDasharray="3 3" />
                      <XAxis dataKey="t" stroke="#5d7491" fontSize={10} />
                      <YAxis domain={[0, 100]} stroke="#5d7491" fontSize={10} width={28} />
                      <RTooltip contentStyle={{ background: "#0f2036", border: "1px solid #26446b", fontSize: 11 }} />
                      <RArea dataKey="band" stroke="none" fill="#22d3ee" fillOpacity={0.15} />
                      <Line dataKey="score" stroke="#22d3ee" dot={false} strokeWidth={2} />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
            <div className="min-w-0">
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted">Inputs, rules and contributions</div>
              <Table>
                <thead><tr><Th>Input</Th><Th>Value</Th><Th>Rule</Th><Th>Contrib.</Th><Th>Freshness</Th></tr></thead>
                <tbody>{f.inputs.map((i) => (
                  <tr key={i.key}>
                    <Td><div className="text-[12.5px]">{i.label}</div><div className="text-[10.5px] text-faint">weight {i.weight} · {i.source ?? "no source"}</div>
                      {i.evidence.length > 0 && <div className="mt-0.5 flex flex-wrap gap-1">{i.evidence.slice(0, 4).map((e) => <Id key={e} href={e.startsWith("OBS") ? `/observations/${e}` : e.startsWith("EVT") ? `/events/${e}` : e.startsWith("SRC") ? `/fleet?source=${e}` : undefined}>{e}</Id>)}</div>}</Td>
                    <Td className="tabular-nums">{i.value ?? "—"} {i.value !== null && i.unit !== "flag" && i.unit !== "count" ? i.unit : ""}</Td>
                    <Td className="text-[11.5px] text-muted">{i.rule}</Td>
                    <Td className="tabular-nums">{i.contribution ?? "—"}</Td>
                    <Td><Badge tone={i.freshness === "fresh" ? "ok" : i.freshness === "stale" ? "warn" : "bad"}>{i.freshness}{i.age_hours !== undefined && i.freshness !== "missing" ? ` · ${i.age_hours} h` : ""}</Badge></Td>
                  </tr>
                ))}</tbody>
              </Table>
            </div>
            <div className="space-y-3 text-[12.5px]">
              {(["historical", "current", "projected"] as const).map((k) => (
                <div key={k}>
                  <div className={cn("mb-0.5 text-[11px] font-semibold uppercase tracking-wide", k === "projected" ? "text-model" : k === "current" ? "text-accent" : "text-muted")}>
                    {k === "historical" ? "Historical observations" : k === "current" ? "Current conditions" : "Projected (rule output — not a fact)"}
                  </div>
                  <ul className="ml-4 list-disc space-y-0.5 text-muted">{(f.explanation[k] ?? []).map((l, j) => <li key={j}>{l}</li>)}{(f.explanation[k] ?? []).length === 0 && <li>—</li>}</ul>
                </div>
              ))}
              {f.missing_inputs.length > 0 && <Notice tone="bad">Missing inputs: {f.missing_inputs.map((m) => m.label).join(", ")}.</Notice>}
              <div>
                <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-wide text-ok">Recommended verification steps</div>
                <ul className="ml-4 list-disc space-y-0.5 text-muted">{f.recommended_steps.map((s, j) => <li key={j}>{s}</li>)}</ul>
              </div>
              <details><summary className="cursor-pointer text-[11.5px] text-faint">Limitations</summary><ul className="ml-4 mt-1 list-disc text-[11.5px] text-faint">{f.limitations.map((l, j) => <li key={j}>{l}</li>)}</ul></details>
            </div>
          </div>
        </Card>
      ))}
      {rules.data && <details className="rounded-lg border border-line bg-panel p-3 text-[12px]"><summary className="cursor-pointer font-semibold">Rule-set documentation (JSON)</summary><pre className="mono mt-2 max-h-80 overflow-auto text-[10.5px] text-muted">{JSON.stringify(rules.data, null, 2)}</pre></details>}
      {reviewing && <ReviewForecast f={reviewing} onClose={() => setReviewing(null)} />}
    </div>
  );
}

function ScoreGauge({ f }: { f: Forecast }) {
  const color = f.category === "high" ? "#f0605d" : f.category === "elevated" ? "#f5b544" : f.category === "moderate" ? "#93c5fd" : "#34d399";
  return (
    <div className="rounded-lg border border-line bg-panel-2 p-3">
      <div className="flex items-baseline justify-between">
        <div className="text-[11px] font-semibold uppercase tracking-wide text-muted">Rule score</div>
        <StatusBadge status={f.category} />
      </div>
      <div className="text-4xl font-semibold tabular-nums" style={{ color }}>{f.score.toFixed(0)}</div>
      <div className="relative mt-2 h-3 rounded-full bg-[linear-gradient(90deg,#34d399_0%,#93c5fd_25%,#f5b544_50%,#f0605d_75%)] opacity-50" aria-hidden>
        <div className="absolute inset-y-0 rounded-full border-2 border-white/80 bg-white/20" style={{ left: `${f.band_low}%`, width: `max(${f.band_high - f.band_low}%, 3px)` }} title="score band" />
        <div className="absolute -top-1 h-5 w-1 rounded bg-white" style={{ left: `calc(${f.score}% - 2px)` }} />
      </div>
      <div className="mt-1.5 text-[11.5px] text-muted">Band {f.band_low.toFixed(0)}–{f.band_high.toFixed(0)} · {f.band_high - f.band_low < 5 ? "inputs complete" : "uncertain — see missing/stale inputs"}</div>
    </div>
  );
}

function ReviewForecast({ f, onClose }: { f: Forecast; onClose: () => void }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => api.post(`/forecasts/${f.id}/review`, { note }),
    onSuccess: () => { toast.success("Review recorded"); qc.invalidateQueries({ queryKey: ["forecasts"] }); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`Review ${f.id}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={note.trim().length < 3} loading={m.isPending} onClick={() => m.mutate()}>Record review</Button></>}>
      <Field label="Review note"><Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Checked inputs; drainage inspection scheduled" /></Field>
    </Modal>
  );
}

function AnalysisAlerts() {
  const q = useQuery({ queryKey: ["alerts", "analysis"], queryFn: () => api.get<Page<Alert>>("/alerts", {
    alert_type: ["significant_change", "elevated_risk_indicator", "forecast_incomplete_data", "sensor_anomaly", "sudden_environmental_change", "missing_scheduled_observation"], limit: 100 }) });
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <Skeleton className="h-48" />;
  return (
    <Card bodyClassName="p-0" title="Alerts from analysis rules" actions={<Link href="/events" className="text-[12px] text-accent hover:underline">Manage in Alerts & Events →</Link>}>
      <Table>
        <thead><tr><Th>Severity</Th><Th>Alert</Th><Th>Reason</Th><Th>Status</Th><Th>Raised</Th></tr></thead>
        <tbody>{q.data.items.map((a) => (
          <tr key={a.id}><Td><SeverityBadge severity={a.severity} /></Td><Td><div className="font-medium">{a.title}</div><Id href={`/events?alert=${a.id}`}>{a.id}</Id></Td>
            <Td className="max-w-md text-[12px] text-muted">{a.reason}</Td><Td><StatusBadge status={a.status} /></Td><Td className="whitespace-nowrap text-muted">{ago(a.created_at)}</Td></tr>
        ))}</tbody>
      </Table>
    </Card>
  );
}
