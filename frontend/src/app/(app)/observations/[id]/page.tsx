"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ObservationBadges, type ObservationDetail } from "@/components/domain/panels";
import { DuplicateDialog, ReviewDialog } from "@/components/domain/reviews";
import { Badge, Button, Card, ErrorState, HealthBadge, Id, KV, Loading, Notice, PageHeader, Select, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtSeconds, fmtTime, titleCase } from "@/lib/format";

const DECISIONS = [["verify", "Verify"], ["under_review", "Mark under review"], ["dismiss", "Dismiss"], ["archive", "Archive"], ["reopen", "Reopen"], ["annotate", "Add analyst note"]] as const;

export default function ObservationPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["observation", id], queryFn: () => api.get<ObservationDetail>(`/observations/${id}`) });
  const [decision, setDecision] = useState<string | null>(null);
  const [dupOpen, setDupOpen] = useState(false);
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading />;
  const o = q.data;
  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`Observation ${o.id}`} title={o.title} subtitle={<>{o.category_label} · {o.source_name}</>}
        actions={can("observation:review") && <>
          <Select aria-label="Review action" value="" onChange={(e) => e.target.value && setDecision(e.target.value)} className="w-48">
            <option value="">Review action…</option>{DECISIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </Select>
          {o.duplicate_of_id && o.status !== "Dismissed" && <Button variant="outline" onClick={() => setDupOpen(true)}>Review duplicate flag</Button>}
        </>} />
      <ObservationBadges o={o} />
      {o.information_class !== "observed_fact" && (
        <Notice tone={o.information_class === "model_interpretation" ? "model" : "warn"}>
          {o.information_class === "model_interpretation" ? "Model-generated interpretation — a hypothesis, not a verified observation." : "Unverified report — treat as a lead until an analyst verifies it."}
        </Notice>
      )}
      <div className="grid gap-4 lg:grid-cols-[1.2fr_1fr]">
        <Card title="Record">
          {o.description && <p className="mb-3 text-[13px] text-muted">{o.description}</p>}
          <KV items={[
            ["Observed at", `${fmtTime(o.observed_at)} (${ago(o.observed_at)})`], ["Ingested at", `${fmtTime(o.ingested_at)} · lag ${fmtSeconds(o.ingest_lag_s)}`],
            ["Timing class", titleCase(o.temporal_class)], ["Simulated", o.simulated ? "yes — synthetic demo data" : "no"],
            ["Information class", o.information_class_label], ["Assertion", o.assertion],
            ["Confidence", o.confidence !== null ? `${o.confidence} — ${o.confidence_method}` : "Not provided"],
            ["Location", o.location ? `${o.location.lat.toFixed(6)}, ${o.location.lon.toFixed(6)}` : "—"],
            ["Area", o.area_id ?? "—"], ["Measurements", Object.entries(o.measurements).map(([k, v]) => `${titleCase(k)}: ${v}`).join(" · ") || "—"],
          ]} />
          {o.analyst_notes && <pre className="mt-3 whitespace-pre-wrap rounded bg-panel-2 p-2 font-sans text-[12px] text-muted">{o.analyst_notes}</pre>}
        </Card>
        <div className="space-y-4">
          <Card title="Provenance">
            <KV items={[
              ["Source", o.source ? <span key="s">{o.source.name} <HealthBadge status={o.source.health.status} reason={o.source.health.reason} /></span> : o.data_source_id],
              ["Source type", o.source?.source_type_label ?? "—"], ["Adapter", o.source?.adapter_label ?? "—"],
              ["Event", o.event ? <span key="e"><Id href={`/events/${o.event.id}`}>{o.event.id}</Id> {o.event.title} {o.event_relation === "contradicting" && <Badge tone="bad">contradicts</Badge>}</span> : "—"],
              ["Duplicate of", o.duplicate_of ? <span key="d"><Id href={`/observations/${o.duplicate_of.id}`}>{o.duplicate_of.id}</Id> (score {o.duplicate_score?.toFixed(2)}; {o.duplicate_detail?.distance_m} m, {o.duplicate_detail?.minutes_apart} min apart)</span> : "—"],
              ["Flagged copies", o.possible_duplicates_of_this.map((d) => d.id).join(", ") || "—"],
              ["From findings", o.linked_findings.map((f) => f.id).join(", ") || "—"],
            ]} />
          </Card>
          <Card title="Review history" bodyClassName="p-0">
            <ul className="divide-y divide-line text-[12.5px]">
              {o.reviews.map((r, i) => <li key={i} className="px-3.5 py-2"><b>{titleCase(r.decision)}</b> {r.from_status} → {r.to_status}<div className="text-muted">{r.reason}</div><div className="text-[11px] text-faint">{r.reviewer} · {ago(r.at)}</div></li>)}
              {o.reviews.length === 0 && <li className="px-3.5 py-2 text-muted">Not reviewed yet <StatusBadge status={o.status} /></li>}
            </ul>
          </Card>
        </div>
      </div>
      {o.assets.length > 0 && (
        <Card title="Associated media">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {o.assets.map((a) => (
              <a key={a.id} href={a.url} target="_blank" rel="noreferrer" className="overflow-hidden rounded border border-line">
                <img src={a.url} alt={a.title} className="w-full" />
                <div className="px-2 py-1 text-[11.5px] text-muted">{a.id} · {a.title} · {fmtTime(a.captured_at)}</div>
              </a>
            ))}
          </div>
        </Card>
      )}
      {decision && <ReviewDialog kind="observations" id={o.id} decision={decision} onClose={() => setDecision(null)} />}
      {dupOpen && <DuplicateDialog o={o} onClose={() => setDupOpen(false)} />}
    </div>
  );
}
