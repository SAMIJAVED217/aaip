"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { ObservationBadges } from "@/components/domain/panels";
import { ReviewDialog } from "@/components/domain/reviews";
import {
  Badge, Button, Card, ErrorState, Field, Id, Input, KV, Loading, Modal, Notice, PageHeader, Select, SeverityBadge, StatusBadge,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtTime, titleCase } from "@/lib/format";
import type { Alert, Asset, EventRec, Observation } from "@/lib/types";

type Obs = Observation & { assets: Asset[]; link_note: string };
type Detail = EventRec & {
  supporting: Obs[]; contradicting: Obs[]; related_events: (EventRec & { reason: string })[]; alerts: Alert[];
  reviews: { decision: string; from_status: string; to_status: string; reason: string; reviewer: string; at: string }[];
  history: { action: string; summary: string; actor: string; at: string }[]; system_note: string | null;
};

const DECISIONS = [["verify", "Verify"], ["under_review", "Mark under review"], ["dismiss", "Dismiss"], ["archive", "Archive"], ["reopen", "Reopen"], ["annotate", "Add analyst note"]] as const;

export default function EventPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["event", id], queryFn: () => api.get<Detail>(`/events/${id}`) });
  const [decision, setDecision] = useState<string | null>(null);
  const [linkOpen, setLinkOpen] = useState(false);
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading />;
  const e = q.data;
  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`Event ${e.id}`} title={e.title}
        subtitle={<>{e.category_label} · first {fmtTime(e.first_observed_at)} · last {fmtTime(e.last_observed_at)}</>}
        actions={<>
          <StatusBadge status={e.status} />
          {can("observation:review") && <>
            <Select aria-label="Review action" value="" onChange={(ev) => ev.target.value && setDecision(ev.target.value)} className="w-48">
              <option value="">Review action…</option>{DECISIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </Select>
            <Button variant="outline" onClick={() => setLinkOpen(true)}>Link observation</Button>
          </>}
        </>} />
      {e.system_note && <Notice tone="warn">{e.system_note}</Notice>}
      <p className="text-[13px] text-muted">{e.description}</p>
      {e.analyst_notes && <Card title="Analyst notes"><pre className="whitespace-pre-wrap font-sans text-[12.5px] text-muted">{e.analyst_notes}</pre></Card>}

      <div className="grid gap-4 lg:grid-cols-2">
        <EvidenceColumn title={`Supporting evidence (${e.supporting.length})`} tone="ok" items={e.supporting} />
        <EvidenceColumn title={`Contradicting evidence (${e.contradicting.length})`} tone="bad" items={e.contradicting}
          empty="No contradicting evidence recorded." />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Related events" bodyClassName="p-0">
          <ul className="divide-y divide-line text-[12.5px]">
            {e.related_events.map((r) => <li key={r.id} className="px-3.5 py-2"><Id href={`/events/${r.id}`}>{r.id}</Id> {r.title} <StatusBadge status={r.status} /><div className="text-[11.5px] text-muted">{r.reason}</div></li>)}
            {e.related_events.length === 0 && <li className="px-3.5 py-2 text-muted">None</li>}
          </ul>
        </Card>
        <Card title="Alerts" bodyClassName="p-0">
          <ul className="divide-y divide-line text-[12.5px]">
            {e.alerts.map((a) => <li key={a.id} className="px-3.5 py-2"><SeverityBadge severity={a.severity} /> {a.title} <StatusBadge status={a.status} /></li>)}
            {e.alerts.length === 0 && <li className="px-3.5 py-2 text-muted">None</li>}
          </ul>
        </Card>
        <Card title="Review history" bodyClassName="p-0">
          <ul className="divide-y divide-line text-[12.5px]">
            {e.reviews.map((r, i) => <li key={i} className="px-3.5 py-2"><b>{titleCase(r.decision)}</b> {r.from_status} → {r.to_status}<div className="text-muted">{r.reason}</div><div className="text-[11px] text-faint">{r.reviewer} · {ago(r.at)}</div></li>)}
            {e.history.map((h, i) => <li key={`h${i}`} className="px-3.5 py-2 text-muted">{h.summary}<div className="text-[11px] text-faint">{h.actor.split(" <")[0]} · {ago(h.at)}</div></li>)}
            {e.reviews.length + e.history.length === 0 && <li className="px-3.5 py-2 text-muted">No reviews yet</li>}
          </ul>
        </Card>
      </div>
      {decision && <ReviewDialog kind="events" id={e.id} decision={decision} onClose={() => setDecision(null)} conflicting={e.status === "Conflicting"} />}
      {linkOpen && <LinkDialog eventId={e.id} onClose={() => setLinkOpen(false)} />}
    </div>
  );
}

function EvidenceColumn({ title, tone, items, empty }: { title: string; tone: "ok" | "bad"; items: Obs[]; empty?: string }) {
  return (
    <Card title={<span className={tone === "ok" ? "text-ok" : "text-bad"}>{title}</span>}>
      <div className="space-y-2.5">
        {items.length === 0 && <p className="text-[12.5px] text-muted">{empty}</p>}
        {items.map((o) => (
          <div key={o.id} className="rounded-md border border-line bg-panel-2 p-2.5">
            <div className="flex flex-wrap items-center gap-1.5"><Id href={`/observations/${o.id}`}>{o.id}</Id><span className="text-[11.5px] text-faint">{fmtTime(o.observed_at)} · {o.source_name}</span></div>
            <div className="mt-0.5 text-[13px] font-medium">{o.title}</div>
            <div className="mt-1"><ObservationBadges o={o} /></div>
            {o.description && <p className="mt-1 text-[12px] text-muted">{o.description}</p>}
            <KV className="mt-1.5 text-[11.5px]" items={[["Confidence", o.confidence !== null ? `${o.confidence} (${o.confidence_method})` : "not provided"], ["Ingest lag", `${Math.round(o.ingest_lag_s / 60)} min`]]} />
            {o.assets.length > 0 && (
              <div className="mt-2 flex gap-2">
                {o.assets.map((a) => <a key={a.id} href={a.url} target="_blank" rel="noreferrer"><img src={a.thumb_url} alt={a.title} className="h-20 rounded border border-line" /></a>)}
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

function LinkDialog({ eventId, onClose }: { eventId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [obs, setObs] = useState("");
  const [relation, setRelation] = useState("supporting");
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => api.post(`/events/${eventId}/link`, { observation_id: obs.trim(), relation, note }),
    onSuccess: () => { toast.success("Linked"); qc.invalidateQueries(); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Link an observation"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!obs.trim()} loading={m.isPending} onClick={() => m.mutate()}>Link</Button></>}>
      <div className="space-y-3">
        <Field label="Observation ID"><Input value={obs} onChange={(e) => setObs(e.target.value)} placeholder="OBS-…" /></Field>
        <Field label="Relation"><Select value={relation} onChange={(e) => setRelation(e.target.value)}><option value="supporting">Supporting</option><option value="contradicting">Contradicting (marks event Conflicting)</option></Select></Field>
        <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </div>
      <Badge tone="muted" className="mt-2">{eventId}</Badge>
    </Modal>
  );
}
