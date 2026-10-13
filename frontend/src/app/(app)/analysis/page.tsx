"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { AssistantPanel } from "@/components/domain/Assistant";
import { Badge, Card, EmptyState, ErrorState, Field, Id, InfoClassBadge, PageHeader, Select, Skeleton, StatusBadge, Table, Td, Th } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, fmtTime, titleCase } from "@/lib/format";
import type { Area, Finding, Mission, Observation, Page } from "@/lib/types";

export default function AnalysisPage() {
  const [missionId, setMissionId] = useState("");
  const [areaId, setAreaId] = useState("");
  const missions = useQuery({ queryKey: ["missions"], queryFn: () => api.get<Mission[]>("/missions") });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const findings = useQuery({ queryKey: ["findings", "pending"], queryFn: () => api.get<Finding[]>("/findings", { status: ["pending_review", "needs_more_evidence"] }) });
  const queue = useQuery({ queryKey: ["observations", "queue"], queryFn: () => api.get<Page<Observation>>("/observations", { status: ["New", "Under Review", "Conflicting"], limit: 100 }) });
  const all = useQuery({ queryKey: ["observations", "summary"], queryFn: () => api.get<Page<Observation>>("/observations", { limit: 200 }) });
  const monitored = areas.data?.filter((a) => a.kind === "monitored") ?? [];

  const summary = monitored.map((a) => {
    const obs = (all.data?.items ?? []).filter((o) => o.area_id === a.id && o.status !== "Dismissed");
    return { area: a, total: obs.length, facts: obs.filter((o) => o.information_class === "observed_fact").length,
      model: obs.filter((o) => o.information_class === "model_interpretation").length,
      unverified: obs.filter((o) => o.information_class === "unverified_report").length,
      verified: obs.filter((o) => o.status === "Verified").length, conflicting: obs.filter((o) => o.status === "Conflicting").length,
      latest: obs[0] };
  });

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module B/C · AI analysis" title="AI Analysis"
        subtitle="Observation summaries, the evidence-linked assistant, and the analyst review queue for machine-generated findings. Model output never becomes a fact without human review." />
      <div className="grid gap-4 xl:grid-cols-[1.1fr_1fr]">
        <div className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="Mission context"><Select aria-label="Mission context" value={missionId} onChange={(e) => setMissionId(e.target.value)}>
              <option value="">None</option>{missions.data?.map((m) => <option key={m.id} value={m.id}>{m.id} — {m.name}</option>)}</Select></Field>
            <Field label="Area context"><Select aria-label="Area context" value={areaId} onChange={(e) => setAreaId(e.target.value)}>
              <option value="">All areas (or mission&apos;s area)</option>{monitored.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
          </div>
          <AssistantPanel key={`${missionId}-${areaId}`} missionId={missionId || undefined} areaId={areaId || undefined} height={600} />
        </div>
        <div className="space-y-4">
          <Card title="Observation summary by area" bodyClassName="p-0">
            {all.error ? <ErrorState error={all.error} /> : !all.data ? <Skeleton className="m-3 h-32" /> : (
              <Table>
                <thead><tr><Th>Area</Th><Th>Total</Th><Th>Direct</Th><Th>Model</Th><Th>Unverified</Th><Th>Verified</Th><Th>Conflicting</Th></tr></thead>
                <tbody>{summary.map((s) => (
                  <tr key={s.area.id}><Td><div className="font-medium">{s.area.name.split("—")[0]}</div><div className="text-[11px] text-faint">{s.area.name.split("—")[1]}</div></Td>
                    <Td className="tabular-nums">{s.total}</Td><Td className="tabular-nums text-ok">{s.facts}</Td><Td className="tabular-nums text-model">{s.model}</Td>
                    <Td className="tabular-nums text-warn">{s.unverified}</Td><Td className="tabular-nums">{s.verified}</Td><Td className="tabular-nums text-bad">{s.conflicting}</Td></tr>
                ))}</tbody>
              </Table>
            )}
          </Card>
          <Card title={`Machine findings awaiting review (${findings.data?.length ?? 0})`} bodyClassName="p-0">
            {findings.error ? <ErrorState error={findings.error} /> : !findings.data ? <Skeleton className="m-3 h-32" /> : findings.data.length === 0 ? <div className="p-3"><EmptyState title="Queue is empty" /></div> : (
              <ul className="divide-y divide-line">{findings.data.map((f) => (
                <li key={f.id} className="px-3.5 py-2">
                  <Link href={`/insights/comparisons/${f.comparison_id}`} className="text-[13px] font-medium hover:text-accent">{f.title}</Link>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
                    <Id>{f.id}</Id><Badge tone={f.origin === "computed" ? "accent" : f.origin === "illustrative_sample" ? "sim" : "ok"}>{titleCase(f.origin)}</Badge>
                    <StatusBadge status={f.status} />{f.change_magnitude !== null && <span>magnitude {f.change_magnitude}</span>}<span>{ago(f.created_at)}</span>
                  </div>
                </li>
              ))}</ul>
            )}
          </Card>
          <Card title={`Observations awaiting review (${queue.data?.total ?? 0})`} bodyClassName="p-0">
            {!queue.data ? <Skeleton className="m-3 h-32" /> : (
              <ul className="max-h-80 divide-y divide-line overflow-y-auto">{queue.data.items.map((o) => (
                <li key={o.id} className="px-3.5 py-2">
                  <Link href={`/observations/${o.id}`} className="text-[13px] hover:text-accent">{o.title}</Link>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted"><Id>{o.id}</Id><InfoClassBadge value={o.information_class} /><StatusBadge status={o.status} /><span>{fmtTime(o.observed_at)}</span></div>
                </li>
              ))}</ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
