"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import Link from "next/link";
import {
  Badge, Card, ErrorState, HealthBadge, Id, InfoClassBadge, KV, LinkButton, Loading, Modal, SimBadge, StatusBadge, TemporalBadge,
} from "@/components/ui";
import { api } from "@/lib/api";
import { ago, fmtSeconds, fmtTime, titleCase } from "@/lib/format";
import type { Asset, EventRec, Observation, Source } from "@/lib/types";

export type ObservationDetail = Observation & {
  source: Source | null;
  assets: Asset[];
  event: EventRec | null;
  event_relation: string | null;
  duplicate_of: Observation | null;
  duplicate_detail: { distance_m: number; minutes_apart: number; text_similarity: number } | null;
  possible_duplicates_of_this: Observation[];
  reviews: { decision: string; from_status: string; to_status: string; reason: string; reviewer: string; at: string }[];
  linked_findings: { id: string; title: string; status: string; comparison_id: string }[];
};

export function ObservationBadges({ o }: { o: Observation }) {
  return (
    <div className="flex flex-wrap gap-1">
      <StatusBadge status={o.status} />
      <InfoClassBadge value={o.information_class} />
      <TemporalBadge value={o.temporal_class} />
      {o.simulated && <SimBadge />}
      {o.assertion === "absent" && <Badge tone="info" title="This record reports that something was NOT present">reports absence</Badge>}
      {o.duplicate_of_id && <Badge tone="warn">possible duplicate</Badge>}
    </div>
  );
}

export function ObservationSummary({ id, compact }: { id: string; compact?: boolean }) {
  const q = useQuery({ queryKey: ["observation", id], queryFn: () => api.get<ObservationDetail>(`/observations/${id}`) });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorState error={q.error} />;
  const o = q.data!;
  return (
    <div className="space-y-3">
      <div>
        <Id>{o.id}</Id>
        <h3 className="text-[15px] font-semibold leading-snug">{o.title}</h3>
        <div className="mt-1"><ObservationBadges o={o} /></div>
      </div>
      {o.description && <p className="text-[13px] text-muted">{o.description}</p>}
      <KV items={[
        ["Category", o.category_label],
        ["Observed", `${fmtTime(o.observed_at)} (${ago(o.observed_at)})`],
        ["Ingested", `${fmtTime(o.ingested_at)} · lag ${fmtSeconds(o.ingest_lag_s)}`],
        ["Source", <span key="s">{o.source_name} {o.source && <HealthBadge status={o.source.health.status} reason={o.source.health.reason} />}</span>],
        ["Confidence", o.confidence !== null ? `${Math.round(o.confidence * 100)}% — ${o.confidence_method}` : "Not provided (method gives no calibrated confidence)"],
        ["Location", o.location ? `${o.location.lat.toFixed(5)}, ${o.location.lon.toFixed(5)}` : "—"],
        ["Event", o.event ? <span key="e"><Id href={`/events/${o.event.id}`}>{o.event.id}</Id> {o.event.title} {o.event_relation === "contradicting" && <Badge tone="bad">contradicts</Badge>}</span> : "—"],
        ...(Object.keys(o.measurements ?? {}).length ? [["Measurements", Object.entries(o.measurements).map(([k, v]) => `${titleCase(k)}: ${v}`).join(" · ")] as [string, string]] : []),
      ]} />
      {o.duplicate_of && o.duplicate_detail && (
        <div className="rounded-md border border-warn/40 bg-warn/10 p-2.5 text-[12.5px]">
          Possible duplicate of <Id href={`/observations/${o.duplicate_of.id}`}>{o.duplicate_of.id}</Id> — {o.duplicate_detail.distance_m} m apart,
          {" "}{o.duplicate_detail.minutes_apart} min apart, text similarity {Math.round(o.duplicate_detail.text_similarity * 100)}%.
          Flagged only; may be a repeat submission or independent corroboration.
        </div>
      )}
      {!compact && o.assets.length > 0 && (
        <div className="grid grid-cols-2 gap-2">
          {o.assets.map((a) => (
            <a key={a.id} href={a.url} target="_blank" rel="noreferrer" className="group block overflow-hidden rounded border border-line">
              <img src={a.thumb_url} alt={a.title} className="aspect-[4/3] w-full object-cover group-hover:opacity-90" />
              <div className="truncate px-1.5 py-1 text-[11px] text-muted">{a.title}</div>
            </a>
          ))}
        </div>
      )}
      <LinkButton href={`/observations/${o.id}`} size="sm"><ExternalLink className="size-3" /> Open record & review</LinkButton>
    </div>
  );
}

export function EventSummary({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["event", id], queryFn: () => api.get<EventRec & {
    supporting: Observation[]; contradicting: Observation[]; system_note: string | null;
  }>(`/events/${id}`) });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorState error={q.error} />;
  const e = q.data!;
  return (
    <div className="space-y-3">
      <div>
        <Id>{e.id}</Id>
        <h3 className="text-[15px] font-semibold leading-snug">{e.title}</h3>
        <div className="mt-1 flex gap-1"><StatusBadge status={e.status} /><Badge>{e.category_label}</Badge></div>
      </div>
      <p className="text-[13px] text-muted">{e.description}</p>
      <KV items={[["First observed", fmtTime(e.first_observed_at)], ["Last observed", fmtTime(e.last_observed_at)]]} />
      <div>
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-ok">Supporting ({e.supporting.length})</div>
        <ul className="space-y-1 text-[12.5px]">{e.supporting.map((o) => <li key={o.id}><Id href={`/observations/${o.id}`}>{o.id}</Id> {o.title} <InfoClassBadge value={o.information_class} /></li>)}</ul>
      </div>
      {e.contradicting.length > 0 && (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-bad">Contradicting ({e.contradicting.length})</div>
          <ul className="space-y-1 text-[12.5px]">{e.contradicting.map((o) => <li key={o.id}><Id href={`/observations/${o.id}`}>{o.id}</Id> {o.title} <InfoClassBadge value={o.information_class} /></li>)}</ul>
          {e.system_note && <p className="mt-1.5 text-[11.5px] italic text-muted">{e.system_note}</p>}
        </div>
      )}
      <LinkButton href={`/events/${e.id}`} size="sm"><ExternalLink className="size-3" /> Open event & evidence</LinkButton>
    </div>
  );
}

export function SourceSummary({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["source", id], queryFn: () => api.get<Source & {
    recent_readings: { recorded_at: string; ingested_at: string; kind: string; values: Record<string, unknown> }[];
  }>(`/sources/${id}`) });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorState error={q.error} />;
  const s = q.data!;
  return (
    <div className="space-y-3">
      <div>
        <Id>{s.id}</Id>
        <h3 className="text-[15px] font-semibold">{s.name}</h3>
        <div className="mt-1 flex gap-1"><HealthBadge status={s.health.status} reason={s.health.reason} />{s.is_simulated && <SimBadge />}</div>
      </div>
      <KV items={[
        ["Type", s.source_type_label], ["Adapter", `${s.adapter_label} (${s.adapter_mode})`], ["Status reason", s.health.reason],
        ["Last success", s.last_success_at ? `${fmtTime(s.last_success_at)} (${ago(s.last_success_at)})` : "never"],
        ["Expected every", s.expected_interval_s ? fmtSeconds(s.expected_interval_s) : "—"],
        ["Last error", s.last_error ?? "—"],
      ]} />
      {s.recent_readings.length > 0 && (
        <div className="text-[12px]">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted">Latest reading ({s.recent_readings[0].kind})</div>
          <div className="mono rounded bg-panel-2 p-2 text-[11px] text-muted">
            {Object.entries(s.recent_readings[0].values).map(([k, v]) => `${k}: ${String(v)}`).join("  ·  ")}
          </div>
        </div>
      )}
      <LinkButton href={`/fleet?source=${s.id}`} size="sm"><ExternalLink className="size-3" /> Source details</LinkButton>
    </div>
  );
}

export function CompareObservations({ ids, open, onOpenChange }: { ids: string[]; open: boolean; onOpenChange: (o: boolean) => void }) {
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Compare observations" description="Side by side — the platform does not decide which account is correct." wide>
      <div className="grid gap-4 md:grid-cols-2">
        {ids.map((id) => <Card key={id}><ObservationSummary id={id} /></Card>)}
      </div>
      {ids.length === 2 && <CompareDelta a={ids[0]} b={ids[1]} />}
    </Modal>
  );
}

function CompareDelta({ a, b }: { a: string; b: string }) {
  const qa = useQuery({ queryKey: ["observation", a], queryFn: () => api.get<ObservationDetail>(`/observations/${a}`) });
  const qb = useQuery({ queryKey: ["observation", b], queryFn: () => api.get<ObservationDetail>(`/observations/${b}`) });
  if (!qa.data || !qb.data) return null;
  const mins = Math.abs(new Date(qa.data.observed_at).getTime() - new Date(qb.data.observed_at).getTime()) / 60000;
  const disagree = qa.data.category === qb.data.category && qa.data.assertion !== qb.data.assertion;
  return (
    <div className="mt-3 rounded-md border border-line bg-panel-2 p-3 text-[12.5px] text-muted">
      {mins.toFixed(0)} minutes apart · categories: {qa.data.category_label} / {qb.data.category_label} ·
      {disagree ? <span className="text-bad"> the two records make opposite assertions.</span> : " assertions do not directly conflict."}
      {" "}Classes: {qa.data.information_class_label} vs {qb.data.information_class_label}.
      {" "}<Link className="text-accent hover:underline" href={qa.data.event ? `/events/${qa.data.event.id}` : "/events"}>Review in event</Link>
    </div>
  );
}
