"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, AlertTriangle, Database, Eye, Plane, Route, Split } from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { OpsMap } from "@/components/map/OpsMap";
import { DEFAULT_LAYERS, type MapConfig, type MapData } from "@/components/map/types";
import {
  Card, EmptyState, ErrorState, HealthBadge, Id, InfoClassBadge, LinkButton, PageHeader, SeverityBadge, SimBadge, Skeleton,
  Stat, StatusBadge, Table, Td, TemporalBadge, Th,
} from "@/components/ui";
import { SiteGlance } from "@/components/domain/SiteGlance";
import { api } from "@/lib/api";
import { ago, fmtTime, titleCase } from "@/lib/format";
import type { Alert, Health, Observation, Report } from "@/lib/types";

type Overview = {
  generated_at: string;
  metrics: {
    aircraft_registered: number; aircraft_telemetry_online: number; aircraft_in_simulated_flight: number;
    sources_total: number; sources_by_status: Record<string, number>; active_simulated_missions: number;
    missions_awaiting_review: number; observations_awaiting_review: number; conflicting_events: number;
    alerts_open: number; alerts_by_severity: Record<string, number>;
  };
  source_health: ({ id: string; name: string; source_type: string } & Health)[];
  observations_by_source_type_7d: Record<string, number>;
  recent_observations: Observation[];
  recent_activity: { id: number; action: string; summary: string; actor: string; entity_type: string; entity_id: string | null; at: string }[];
  top_alerts: Alert[];
  recent_reports: Report[];
};

export default function OverviewPage() {
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api.get<Overview>("/dashboard/overview"), refetchInterval: 15_000 });
  const cfg = useQuery({ queryKey: ["map-config"], queryFn: () => api.get<MapConfig>("/map/config"), staleTime: Infinity });
  const feats = useQuery({ queryKey: ["map-features", "overview"], queryFn: () => api.get<MapData>("/map/features"), refetchInterval: 15_000 });

  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const m = d?.metrics;
  const degraded = (m?.sources_by_status.stale ?? 0) + (m?.sources_by_status.offline ?? 0);
  const chart = Object.entries(d?.observations_by_source_type_7d ?? {}).map(([k, v]) => ({ type: titleCase(k), count: v }));

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Unified Aerial Intelligence" title="Overview"
        subtitle={<>Every figure below is computed from stored records{d && <> · refreshed {ago(d.generated_at)}</>}.</>}
        actions={<><SimBadge /><LinkButton href="/operational-picture" variant="primary">Open operational picture</LinkButton></>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {!m ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-[82px]" />) : <>
          <Stat label="Aircraft" icon={<Plane className="size-4" />} value={m.aircraft_registered}
            hint={`${m.aircraft_telemetry_online} telemetry online · ${m.aircraft_in_simulated_flight} in sim flight`} href="/fleet" />
          <Stat label="Data sources" icon={<Database className="size-4" />} value={m.sources_total} tone={degraded ? "warn" : "ok"}
            hint={`${m.sources_by_status.online ?? 0} online · ${m.sources_by_status.delayed ?? 0} delayed · ${degraded} stale/offline`} href="/fleet" />
          <Stat label="Active missions" icon={<Route className="size-4" />} value={m.active_simulated_missions}
            hint={`${m.missions_awaiting_review} awaiting review · simulated only`} href="/missions" />
          <Stat label="Awaiting review" icon={<Eye className="size-4" />} value={m.observations_awaiting_review} tone="accent"
            hint="Observations New / Under Review" href="/events?tab=observations" />
          <Stat label="Conflicts" icon={<Split className="size-4" />} value={m.conflicting_events} tone={m.conflicting_events ? "bad" : "ok"}
            hint="Events with contradicting evidence" href="/events?status=Conflicting" />
          <Stat label="Open alerts" icon={<AlertTriangle className="size-4" />} value={m.alerts_open} tone={m.alerts_open ? "warn" : "ok"}
            hint={`${m.alerts_by_severity.critical ?? 0} critical · ${m.alerts_by_severity.warning ?? 0} warning · ${m.alerts_by_severity.info ?? 0} info`} href="/events" />
        </>}
      </div>

      <SiteGlance areas={feats.data?.areas} />

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card title="Operational picture" subtitle="Fictional site · AI-generated aerial picture" bodyClassName="p-2"
          actions={<LinkButton href="/operational-picture" size="sm">Full map</LinkButton>}>
          {cfg.data ? <OpsMap config={cfg.data} data={feats.data} layers={{ ...DEFAULT_LAYERS, assets: false, weather: false }} height={380} />
            : <Skeleton className="h-[380px]" />}
        </Card>
        <Card title="Alerts requiring attention" actions={<LinkButton href="/events" size="sm">All alerts</LinkButton>} bodyClassName="p-0">
          {!d ? <Skeleton className="m-3 h-40" /> : d.top_alerts.length === 0 ? <div className="p-3"><EmptyState title="No open alerts" /></div> : (
            <ul className="divide-y divide-line">
              {d.top_alerts.map((a) => (
                <li key={a.id} className="px-3.5 py-2.5">
                  <div className="flex items-center gap-2"><SeverityBadge severity={a.severity} /><span className="truncate text-[13px] font-medium">{a.title}</span></div>
                  <p className="mt-0.5 line-clamp-2 text-[12px] text-muted">{a.reason}</p>
                  <div className="mt-0.5 text-[11px] text-faint">{titleCase(a.alert_type)} · {ago(a.created_at)} · <Id href={`/events?alert=${a.id}`}>{a.id}</Id></div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Live feeds & data-source health" className="xl:col-span-2" bodyClassName="p-0"
          actions={<LinkButton href="/fleet" size="sm">Fleet & sources</LinkButton>}>
          <Table>
            <thead><tr><Th>Source</Th><Th>Type</Th><Th>Status</Th><Th>Last update</Th><Th>Reason</Th></tr></thead>
            <tbody>
              {d?.source_health.map((s) => (
                <tr key={s.id}>
                  <td className="border-b border-line/70 px-2.5 py-1.5"><Link className="hover:text-accent" href={`/fleet?source=${s.id}`}>{s.name}</Link></td>
                  <td className="border-b border-line/70 px-2.5 py-1.5 text-muted">{titleCase(s.source_type)}</td>
                  <td className="border-b border-line/70 px-2.5 py-1.5"><HealthBadge status={s.status} reason={s.reason} /></td>
                  <td className="border-b border-line/70 px-2.5 py-1.5 tabular-nums text-muted">{s.last_success_at ? ago(s.last_success_at) : "—"}</td>
                  <td className="border-b border-line/70 px-2.5 py-1.5 text-[12px] text-muted">{s.reason}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
        <Card title="Observations by source type (7 days)">
          {chart.length === 0 ? <EmptyState title="No observations in the last 7 days" /> : (
            <div className="h-[260px]">
              <ResponsiveContainer>
                <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 16 }}>
                  <XAxis type="number" allowDecimals={false} stroke="#5d7491" fontSize={11} />
                  <YAxis type="category" dataKey="type" width={130} stroke="#8da3bc" fontSize={11} />
                  <RTooltip contentStyle={{ background: "#0f2036", border: "1px solid #26446b", fontSize: 12 }} cursor={{ fill: "#142a45" }} />
                  <Bar dataKey="count" fill="#22d3ee" radius={[0, 3, 3, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Recent observations" className="xl:col-span-2" bodyClassName="p-0"
          actions={<LinkButton href="/events?tab=observations" size="sm">Event queue</LinkButton>}>
          <Table>
            <thead><tr><Th>ID</Th><Th>Observed</Th><Th>Title</Th><Th>Class</Th><Th>Timing</Th><Th>Status</Th></tr></thead>
            <tbody>
              {d?.recent_observations.map((o) => (
                <tr key={o.id}>
                  <Td><Id href={`/observations/${o.id}`}>{o.id}</Id></Td>
                  <Td className="whitespace-nowrap tabular-nums text-muted">{fmtTime(o.observed_at)}</Td>
                  <Td><div className="font-medium">{o.title}</div><div className="text-[11px] text-muted">{o.source_name}</div></Td>
                  <Td><InfoClassBadge value={o.information_class} /></Td>
                  <Td><div className="flex flex-wrap gap-1"><TemporalBadge value={o.temporal_class} />{o.simulated && <SimBadge />}</div></Td>
                  <Td><StatusBadge status={o.status} /></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
        <div className="space-y-4">
          <Card title="Recent activity" bodyClassName="p-0">
            <ul className="divide-y divide-line">
              {d?.recent_activity.map((a) => (
                <li key={a.id} className="flex gap-2.5 px-3.5 py-2">
                  <Activity className="mt-0.5 size-3.5 shrink-0 text-accent" />
                  <div className="min-w-0 text-[12.5px]">
                    <div className="truncate text-ink">{a.summary}</div>
                    <div className="truncate text-[11px] text-faint">{a.actor.split(" <")[0]} · {ago(a.at)}</div>
                  </div>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Recent reports" bodyClassName="p-0" actions={<LinkButton href="/reports" size="sm">Reports</LinkButton>}>
            <ul className="divide-y divide-line">
              {d?.recent_reports.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-2 px-3.5 py-2 text-[12.5px]">
                  <Link href={`/reports/${r.id}`} className="truncate hover:text-accent">{r.title}</Link>
                  <StatusBadge status={r.status} />
                </li>
              ))}
              {d && d.recent_reports.length === 0 && <li className="p-3 text-xs text-muted">No reports yet.</li>}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}
