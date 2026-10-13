"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { EmptyState, ErrorState, Id, LinkButton, Meter, Notice, PageHeader, Skeleton, StatusBadge, Table, Td, Th } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtTime, titleCase } from "@/lib/format";
import type { Area, Mission } from "@/lib/types";

export default function MissionsPage() {
  const { can } = useAuth();
  const router = useRouter();
  const q = useQuery({ queryKey: ["missions"], queryFn: () => api.get<Mission[]>("/missions"), refetchInterval: 10_000 });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const areaName = (id: string) => areas.data?.find((a) => a.id === id)?.name.split("—")[0].trim() ?? id;

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module B · Mission support" title="Mission Planning"
        subtitle="Plan lawful inspection, environmental-monitoring and emergency-support missions. Plans are simulations reviewed by a human; nothing here commands an aircraft."
        actions={can("mission:edit") && <LinkButton href="/missions/new" variant="primary"><Plus className="size-4" /> New mission</LinkButton>} />
      <Notice tone="sim">Lifecycle: Draft → Awaiting Review → Approved → Simulated In Progress → Completed → Report Generated. Approval requires a different user with approval rights.</Notice>
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <Skeleton className="h-64" /> : q.data.length === 0 ? (
        <EmptyState title="No missions yet" action={can("mission:edit") && <LinkButton href="/missions/new" variant="primary">Create the first mission</LinkButton>} />
      ) : (
        <div className="rounded-lg border border-line bg-panel">
          <Table>
            <thead><tr><Th>Mission</Th><Th>Objective</Th><Th>Area</Th><Th>Aircraft</Th><Th>Planned start</Th><Th>Selected route (simulated)</Th><Th>Status</Th></tr></thead>
            <tbody>
              {q.data.map((m) => (
                <tr key={m.id} className="cursor-pointer hover:bg-panel-2" onClick={() => router.push(`/missions/${m.id}`)}>
                  <Td><div className="font-medium">{m.name}</div><Id>{m.id}</Id></Td>
                  <Td className="text-muted">{titleCase(m.objective_type)}</Td>
                  <Td className="text-muted">{areaName(m.area_id)}</Td>
                  <Td className="mono text-[12px]">{m.aircraft_id}</Td>
                  <Td className="whitespace-nowrap text-muted">{fmtTime(m.planned_start)}<div className="text-[11px] text-faint">created {ago(m.created_at)}</div></Td>
                  <Td className="text-[12px] text-muted">
                    {m.selected_route_metrics ? <>{m.selected_route_metrics.duration_min} min · battery {m.selected_route_metrics.battery_used_pct}% · coverage {m.selected_route_metrics.coverage_pct}%</> : "—"}
                    {m.simulation?.active && <div className="mt-1 flex items-center gap-2"><Meter value={m.simulation.progress * 100} className="w-24" /><span className="text-sim">{Math.round(m.simulation.progress * 100)}%</span></div>}
                  </Td>
                  <Td><StatusBadge status={m.status} /></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </div>
  );
}
