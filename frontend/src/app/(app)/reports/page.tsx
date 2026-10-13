"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { FilePlus2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import {
  Button, EmptyState, ErrorState, Field, Id, Input, Modal, Notice, PageHeader, Select, Skeleton, StatusBadge, Table, Td, Th,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime, toLocalInput } from "@/lib/format";
import type { Area, Comparison, EventRec, Forecast, Mission, Page, Report } from "@/lib/types";

export default function ReportsPage() {
  const { can } = useAuth();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["reports"], queryFn: () => api.get<Report[]>("/reports") });
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Shared report builder" title="Intelligence Reports"
        subtitle="Structured 13-section reports with provenance links to every observation, event, comparison, forecast and mission they cite. Drafts are system-assembled; analysts write the conclusions and finalise."
        actions={can("report:create") && <Button variant="primary" onClick={() => setOpen(true)}><FilePlus2 className="size-4" /> New report</Button>} />
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <Skeleton className="h-48" /> : q.data.length === 0 ? <EmptyState title="No reports yet" /> : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>Report</Th><Th>Period</Th><Th>Author</Th><Th>Evidence links</Th><Th>Status</Th><Th>Export</Th></tr></thead>
            <tbody>{q.data.map((r) => (
              <tr key={r.id} className="cursor-pointer hover:bg-panel-2" onClick={() => router.push(`/reports/${r.id}`)}>
                <Td><div className="font-medium">{r.title}</div><Id>{r.id}</Id></Td>
                <Td className="whitespace-nowrap text-muted">{fmtTime(r.period_start)} → {fmtTime(r.period_end)}</Td>
                <Td className="text-muted">{r.created_by_name}</Td>
                <Td className="tabular-nums">{r.evidence_count}</Td>
                <Td><StatusBadge status={r.status} /></Td>
                <Td onClick={(e) => e.stopPropagation()}>{can("report:export") && <div className="flex gap-1">
                  {["pdf", "csv", "json"].map((f) => <a key={f} className="rounded border border-line-2 px-1.5 py-0.5 text-[11px] uppercase text-accent hover:border-accent" href={`/api/reports/${r.id}/export?format=${f}`}>{f}</a>)}
                </div>}</Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
      )}
      {open && <NewReport onClose={() => setOpen(false)} />}
    </div>
  );
}

function NewReport({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const events = useQuery({ queryKey: ["events", "all"], queryFn: () => api.get<Page<EventRec>>("/events", { limit: 200 }) });
  const comps = useQuery({ queryKey: ["comparisons"], queryFn: () => api.get<Comparison[]>("/comparisons") });
  const fcs = useQuery({ queryKey: ["forecasts"], queryFn: () => api.get<Forecast[]>("/forecasts") });
  const missions = useQuery({ queryKey: ["missions"], queryFn: () => api.get<Mission[]>("/missions") });
  const [now] = useState(() => Date.now());
  const [title, setTitle] = useState("Situation assessment");
  const [areaId, setAreaId] = useState("");
  const [start, setStart] = useState(toLocalInput(new Date(now - 48 * 3600e3)));
  const [end, setEnd] = useState(toLocalInput(new Date(now)));
  const [sel, setSel] = useState<{ events: string[]; comparisons: string[]; forecasts: string[]; missions: string[] }>({ events: [], comparisons: [], forecasts: [], missions: [] });
  const [includeDismissed, setIncludeDismissed] = useState(false);
  const toggle = (k: keyof typeof sel, id: string) => setSel((s) => ({ ...s, [k]: s[k].includes(id) ? s[k].filter((x) => x !== id) : [...s[k], id] }));
  const inArea = <T extends { area_id: string | null }>(xs: T[] | undefined) => (xs ?? []).filter((x) => !areaId || x.area_id === areaId);
  const m = useMutation({
    mutationFn: () => api.post<Report>("/reports", {
      title, area_id: areaId || undefined, period_start: new Date(start).toISOString(), period_end: new Date(end).toISOString(),
      event_ids: sel.events.length ? sel.events : undefined, comparison_ids: sel.comparisons.length ? sel.comparisons : undefined,
      forecast_ids: sel.forecasts.length ? sel.forecasts : undefined, mission_ids: sel.missions.length ? sel.missions : undefined,
      include_dismissed: includeDismissed,
    }),
    onSuccess: (r) => { toast.success(`Draft ${r.id} generated`); router.push(`/reports/${r.id}`); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Generate intelligence report" wide
      description="Leave selections empty to include everything in the area and period."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={m.isPending} disabled={title.length < 5} onClick={() => m.mutate()}>Generate draft</Button></>}>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="md:col-span-2"><Field label="Title" required><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field></div>
        <Field label="Monitored area"><Select value={areaId} onChange={(e) => setAreaId(e.target.value)}><option value="">All areas</option>{areas.data?.filter((a) => a.kind === "monitored").map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <div className="grid grid-cols-2 gap-2">
          <Field label="From"><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="To"><Input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        </div>
        <Field group label="Events"><Pick sel={sel} toggle={toggle} k="events" items={inArea(events.data?.items).map((e) => ({ id: e.id, label: `${e.title} (${e.status})` }))} /></Field>
        <Field group label="Imagery comparisons"><Pick sel={sel} toggle={toggle} k="comparisons" items={inArea(comps.data).map((c) => ({ id: c.id, label: c.title }))} /></Field>
        <Field group label="Forecasts"><Pick sel={sel} toggle={toggle} k="forecasts" items={(fcs.data ?? []).filter((f) => !areaId || f.area_id === areaId).map((f) => ({ id: f.id, label: `${f.risk_type} ${f.score.toFixed(0)}` }))} /></Field>
        <Field group label="Missions"><Pick sel={sel} toggle={toggle} k="missions" items={(missions.data ?? []).filter((x) => !areaId || x.area_id === areaId).map((x) => ({ id: x.id, label: `${x.name} (${x.status})` }))} /></Field>
        <label className="flex items-center gap-1.5 text-[12.5px] text-muted md:col-span-2"><input type="checkbox" className="accent-[#22d3ee]" checked={includeDismissed} onChange={(e) => setIncludeDismissed(e.target.checked)} /> Include dismissed observations</label>
        <div className="md:col-span-2"><Notice tone="info">Unresolved conflicts, stale sources, missing forecast inputs and unobserved sectors are always included in section 10.</Notice></div>
      </div>
    </Modal>
  );
}

type SelKey = "events" | "comparisons" | "forecasts" | "missions";
function Pick({ sel, toggle, k, items }: {
  sel: Record<SelKey, string[]>; toggle: (k: SelKey, id: string) => void; k: SelKey; items: { id: string; label: string }[];
}) {
  return (
    <div className="max-h-32 space-y-0.5 overflow-y-auto rounded border border-line p-1.5 text-[12px]">
      {items.length === 0 && <div className="text-faint">None in scope</div>}
      {items.map((i) => (
        <label key={i.id} className="flex items-start gap-1.5">
          <input type="checkbox" className="mt-0.5 accent-[#22d3ee]" checked={sel[k].includes(i.id)} onChange={() => toggle(k, i.id)} />
          <span><span className="mono text-accent">{i.id}</span> {i.label}</span>
        </label>
      ))}
    </div>
  );
}
