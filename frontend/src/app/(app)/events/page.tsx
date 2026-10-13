"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ScanSearch } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";
import { NewObservationDialog } from "@/components/domain/NewObservation";
import { ObservationBadges } from "@/components/domain/panels";
import { DuplicateDialog } from "@/components/domain/reviews";
import {
  Badge, Button, Card, EmptyState, ErrorState, Field, Id, Input, InfoClassBadge, Loading, Modal, Notice, PageHeader, Select, SeverityBadge,
  Skeleton, StatusBadge, Table, Tabs, TabsContent, TabsList, TabsTrigger, Td, Textarea, Th,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, cn, fmtTime, titleCase } from "@/lib/format";
import type { Alert, EventRec, Observation, Page } from "@/lib/types";

export default function EventsPage() {
  return <Suspense fallback={<Loading />}><Events /></Suspense>;
}

function Events() {
  const params = useSearchParams();
  const router = useRouter();
  const { can } = useAuth();
  const [newOpen, setNewOpen] = useState(false);
  const tab = params.get("tab") ?? (params.get("status") ? "events" : "alerts");
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module A · Event management" title="Alerts & Events"
        subtitle="Searchable alert queue, events with supporting and contradicting evidence, possible duplicates and status management. Every change is audited."
        actions={can("observation:create") && <Button variant="primary" onClick={() => setNewOpen(true)}><Plus className="size-4" /> New observation</Button>} />
      <Tabs value={tab} onValueChange={(v) => router.replace(`/events?tab=${v}`, { scroll: false })}>
        <TabsList>
          <TabsTrigger value="alerts">Alerts</TabsTrigger>
          <TabsTrigger value="events">Events</TabsTrigger>
          <TabsTrigger value="observations">Observations</TabsTrigger>
          <TabsTrigger value="conflicts">Conflicts</TabsTrigger>
          <TabsTrigger value="duplicates">Possible duplicates</TabsTrigger>
        </TabsList>
        <TabsContent value="alerts"><AlertsQueue highlight={params.get("alert")} /></TabsContent>
        <TabsContent value="events"><EventsTable initialStatus={params.get("status") ?? ""} /></TabsContent>
        <TabsContent value="observations"><ObservationsTable /></TabsContent>
        <TabsContent value="conflicts"><Conflicts /></TabsContent>
        <TabsContent value="duplicates"><Duplicates /></TabsContent>
      </Tabs>
      <NewObservationDialog open={newOpen} onOpenChange={setNewOpen} />
    </div>
  );
}

function AlertsQueue({ highlight }: { highlight: string | null }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [status, setStatus] = useState("open,escalated,acknowledged");
  const [severity, setSeverity] = useState("");
  const q = useQuery({
    queryKey: ["alerts", status, severity],
    queryFn: () => api.get<Page<Alert>>("/alerts", { status: status ? status.split(",") : undefined, severity: severity ? [severity] : undefined, limit: 200 }),
    refetchInterval: 15_000,
  });
  const [act, setAct] = useState<{ a: Alert; action: string } | null>(null);
  const evaluate = useMutation({
    mutationFn: () => api.post<{ raised_or_updated: Record<string, number> }>("/alerts/evaluate"),
    onSuccess: () => { toast.success("Alert rules re-evaluated"); qc.invalidateQueries({ queryKey: ["alerts"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Alert status" value={status} onChange={(e) => setStatus(e.target.value)} className="w-56">
          <option value="open,escalated,acknowledged">Active (open/ack/escalated)</option><option value="open">Open</option><option value="escalated">Escalated</option>
          <option value="acknowledged">Acknowledged</option><option value="dismissed">Dismissed</option><option value="resolved">Resolved</option><option value="">All</option>
        </Select>
        <Select aria-label="Severity" value={severity} onChange={(e) => setSeverity(e.target.value)} className="w-40">
          <option value="">All severities</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option>
        </Select>
        {can("alert:manage") && <Button variant="outline" onClick={() => evaluate.mutate()} loading={evaluate.isPending}>Re-run alert rules</Button>}
        <span className="text-[12px] text-muted">{q.data?.total ?? 0} alert(s) · thresholds configurable in Settings</span>
      </div>
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <Skeleton className="h-60" /> : q.data.items.length === 0 ? <EmptyState title="No alerts match" /> : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>Severity</Th><Th>Alert</Th><Th>Reason</Th><Th>Related</Th><Th>Status</Th><Th>Updated</Th><Th>Actions</Th></tr></thead>
            <tbody>{q.data.items.map((a) => (
              <tr key={a.id} className={cn(highlight === a.id && "bg-accent/10")}>
                <Td><SeverityBadge severity={a.severity} /></Td>
                <Td><div className="font-medium">{a.title}</div><div className="text-[11px] text-faint">{titleCase(a.alert_type)} · <Id>{a.id}</Id></div></Td>
                <Td className="max-w-md text-[12px] text-muted">{a.reason}
                  {a.notes.length > 0 && <div className="mt-1 text-[11px] text-faint">Last note: {a.notes[a.notes.length - 1].by} — {a.notes[a.notes.length - 1].text}</div>}</Td>
                <Td>{a.entity_id && <Id href={relatedHref(a)}>{a.entity_id}</Id>}</Td>
                <Td><StatusBadge status={a.status} /></Td>
                <Td className="whitespace-nowrap text-muted">{ago(a.updated_at)}</Td>
                <Td>{can("alert:manage") && (
                  <div className="flex flex-wrap gap-1">
                    {a.status === "open" && <Button size="sm" variant="outline" onClick={() => setAct({ a, action: "acknowledge" })}>Ack</Button>}
                    <Button size="sm" variant="ghost" onClick={() => setAct({ a, action: "annotate" })}>Note</Button>
                    {a.status !== "escalated" && a.status !== "dismissed" && <Button size="sm" variant="ghost" onClick={() => setAct({ a, action: "escalate" })}>Escalate</Button>}
                    {a.status !== "dismissed" ? <Button size="sm" variant="ghost" onClick={() => setAct({ a, action: "dismiss" })}>Dismiss</Button>
                      : <Button size="sm" variant="ghost" onClick={() => setAct({ a, action: "reopen" })}>Reopen</Button>}
                  </div>)}</Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
      )}
      {act && <AlertActionDialog a={act.a} action={act.action} onClose={() => setAct(null)} />}
    </div>
  );
}

function relatedHref(a: Alert) {
  switch (a.entity_type) {
    case "event": return `/events/${a.entity_id}`;
    case "observation": return `/observations/${a.entity_id}`;
    case "data_source": return `/fleet?source=${a.entity_id}`;
    case "comparison": return `/insights/comparisons/${a.entity_id}`;
    case "forecast": return `/insights?tab=forecasts`;
    default: return "/operational-picture";
  }
}

function AlertActionDialog({ a, action, onClose }: { a: Alert; action: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const needs = ["dismiss", "annotate", "escalate"].includes(action);
  const m = useMutation({
    mutationFn: () => api.post<Alert>(`/alerts/${a.id}/action`, { action, note }),
    onSuccess: (r) => { toast.success(`${a.id}: ${r.status}`); qc.invalidateQueries({ queryKey: ["alerts"] }); qc.invalidateQueries({ queryKey: ["alerts-open-count"] }); onClose(); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`${titleCase(action)} alert`} description={a.title}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={needs && note.trim().length < 3} loading={m.isPending} onClick={() => m.mutate()}>{titleCase(action)}</Button></>}>
      <Field label={needs ? "Note (required)" : "Note (optional)"} hint={action === "escalate" ? "Escalation raises severity one level." : undefined}>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </Modal>
  );
}

function EventsTable({ initialStatus }: { initialStatus: string }) {
  const [status, setStatus] = useState(initialStatus);
  const [q, setQ] = useState("");
  const r = useQuery({ queryKey: ["events", status, q], queryFn: () => api.get<Page<EventRec>>("/events", { status: status ? [status] : undefined, q: q || undefined, limit: 200 }) });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Select aria-label="Event status" value={status} onChange={(e) => setStatus(e.target.value)} className="w-48">
          <option value="">All statuses</option>{["New", "Under Review", "Verified", "Conflicting", "Dismissed", "Archived"].map((s) => <option key={s}>{s}</option>)}
        </Select>
        <Input aria-label="Search events" placeholder="Search ID or title" value={q} onChange={(e) => setQ(e.target.value)} className="w-64" />
      </div>
      {r.error ? <ErrorState error={r.error} /> : !r.data ? <Skeleton className="h-60" /> : r.data.items.length === 0 ? <EmptyState title="No events match" /> : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>Event</Th><Th>Category</Th><Th>First → last observed</Th><Th>Evidence</Th><Th>Status</Th></tr></thead>
            <tbody>{r.data.items.map((e) => (
              <tr key={e.id}>
                <Td><Link href={`/events/${e.id}`} className="font-medium hover:text-accent">{e.title}</Link><div><Id>{e.id}</Id></div></Td>
                <Td className="text-muted">{e.category_label}</Td>
                <Td className="whitespace-nowrap text-muted">{fmtTime(e.first_observed_at)} → {fmtTime(e.last_observed_at)}</Td>
                <Td><Badge tone="ok">{e.supporting_count} supporting</Badge> {!!e.contradicting_count && <Badge tone="bad">{e.contradicting_count} contradicting</Badge>}</Td>
                <Td><StatusBadge status={e.status} /></Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
      )}
    </div>
  );
}

function ObservationsTable() {
  const [status, setStatus] = useState("");
  const [cls, setCls] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const r = useQuery({
    queryKey: ["observations", status, cls, q, offset],
    queryFn: () => api.get<Page<Observation>>("/observations", { status: status ? [status] : undefined, information_class: cls || undefined, q: q || undefined, limit: 25, offset }),
  });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Select aria-label="Observation status" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} className="w-44">
          <option value="">All statuses</option>{["New", "Under Review", "Verified", "Conflicting", "Dismissed", "Archived"].map((s) => <option key={s}>{s}</option>)}
        </Select>
        <Select aria-label="Information class" value={cls} onChange={(e) => { setCls(e.target.value); setOffset(0); }} className="w-52">
          <option value="">All information classes</option><option value="observed_fact">Observed facts</option><option value="model_interpretation">Model interpretations</option><option value="unverified_report">Unverified reports</option>
        </Select>
        <Input aria-label="Search observations" placeholder="Search ID, title, source" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} className="w-64" />
      </div>
      {r.error ? <ErrorState error={r.error} /> : !r.data ? <Skeleton className="h-60" /> : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>ID</Th><Th>Observed</Th><Th>Title</Th><Th>Source</Th><Th>Flags</Th><Th>Event</Th></tr></thead>
            <tbody>{r.data.items.map((o) => (
              <tr key={o.id}>
                <Td><Id href={`/observations/${o.id}`}>{o.id}</Id></Td>
                <Td className="whitespace-nowrap text-muted">{fmtTime(o.observed_at)}</Td>
                <Td className="max-w-sm"><Link href={`/observations/${o.id}`} className="hover:text-accent">{o.title}</Link></Td>
                <Td className="text-muted">{o.source_name}</Td>
                <Td><ObservationBadges o={o} /></Td>
                <Td>{o.event_id && <Id href={`/events/${o.event_id}`}>{o.event_id}</Id>}</Td>
              </tr>
            ))}</tbody>
          </Table>
          <div className="flex items-center justify-between px-3 py-2 text-[12px] text-muted">
            <span>{r.data.total} total · showing {r.data.offset + 1}–{Math.min(r.data.offset + r.data.limit, r.data.total)}</span>
            <div className="flex gap-1">
              <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</Button>
              <Button size="sm" variant="outline" disabled={offset + 25 >= r.data.total} onClick={() => setOffset(offset + 25)}>Next</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Conflicts() {
  const r = useQuery({ queryKey: ["events", "Conflicting", ""], queryFn: () => api.get<Page<EventRec>>("/events", { status: ["Conflicting"], limit: 100 }) });
  if (r.error) return <ErrorState error={r.error} />;
  if (!r.data) return <Skeleton className="h-40" />;
  return (
    <div className="space-y-3">
      <Notice tone="info">Conflicts arise when an observation asserts the opposite of an event&apos;s supporting evidence at the same place and time. Both accounts are preserved; an analyst decides using independent evidence.</Notice>
      {r.data.items.length === 0 ? <EmptyState title="No unresolved conflicts" /> : r.data.items.map((e) => <ConflictCard key={e.id} id={e.id} />)}
    </div>
  );
}

function ConflictCard({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["event", id], queryFn: () => api.get<EventRec & { supporting: Observation[]; contradicting: Observation[] }>(`/events/${id}`) });
  if (!q.data) return <Skeleton className="h-32" />;
  const e = q.data;
  return (
    <Card title={e.title} subtitle={<><Id>{e.id}</Id> · {e.category_label}</>} actions={<Link href={`/events/${e.id}`} className="text-[12px] text-accent hover:underline">Resolve in event view →</Link>}>
      <div className="grid gap-3 md:grid-cols-2">
        {([["Supporting", e.supporting, "text-ok"], ["Contradicting", e.contradicting, "text-bad"]] as const).map(([label, list, color]) => (
          <div key={label}>
            <div className={cn("mb-1 text-[11px] font-semibold uppercase tracking-wide", color)}>{label}</div>
            <ul className="space-y-1.5">{list.map((o) => (
              <li key={o.id} className="rounded border border-line bg-panel-2 px-2.5 py-1.5 text-[12.5px]">
                <div className="flex flex-wrap items-center gap-1.5"><Id href={`/observations/${o.id}`}>{o.id}</Id><InfoClassBadge value={o.information_class} /><span className="text-faint">{fmtTime(o.observed_at)} · {o.source_name}</span></div>
                <div>{o.title}</div>
              </li>
            ))}</ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Duplicates() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const r = useQuery({ queryKey: ["observations", "dups"], queryFn: () => api.get<Page<Observation>>("/observations", { duplicates_only: true, limit: 100 }) });
  const scan = useMutation({
    mutationFn: () => api.post<{ flagged: unknown[]; thresholds: Record<string, number> }>("/observations/duplicates/scan"),
    onSuccess: (res) => { toast.success(`Scan complete: ${res.flagged.length} newly flagged (window ${res.thresholds.time_window_min} min, ${res.thresholds.distance_m} m)`); qc.invalidateQueries({ queryKey: ["observations"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const [resolving, setResolving] = useState<Observation | null>(null);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        {can("observation:review") && <Button variant="outline" onClick={() => scan.mutate()} loading={scan.isPending}><ScanSearch className="size-3.5" /> Re-run duplicate scan (7 days)</Button>}
        <span className="text-[12px] text-muted">Possible duplicates are flagged only — nothing is deleted. Confirming dismisses the copy; evidence remains in the audit trail.</span>
      </div>
      {r.error ? <ErrorState error={r.error} /> : !r.data ? <Skeleton className="h-40" /> : r.data.items.length === 0 ? <EmptyState title="No possible duplicates" /> : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>Observation</Th><Th>Possible duplicate of</Th><Th>Score</Th><Th>Status</Th><Th /></tr></thead>
            <tbody>{r.data.items.map((o) => (
              <tr key={o.id}>
                <Td><Id href={`/observations/${o.id}`}>{o.id}</Id> <span className="text-[12.5px]">{o.title}</span><div className="text-[11px] text-faint">{fmtTime(o.observed_at)} · {o.source_name}</div></Td>
                <Td><Id href={`/observations/${o.duplicate_of_id}`}>{o.duplicate_of_id}</Id></Td>
                <Td className="tabular-nums">{o.duplicate_score?.toFixed(2)}</Td>
                <Td><StatusBadge status={o.status} /></Td>
                <Td>{can("observation:review") && o.status !== "Dismissed" && <Button size="sm" variant="outline" onClick={() => setResolving(o)}>Review</Button>}</Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
      )}
      {resolving && <DuplicateDialog o={resolving} onClose={() => setResolving(null)} />}
    </div>
  );
}
