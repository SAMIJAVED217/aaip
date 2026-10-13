"use client";

import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { Fragment, useState } from "react";
import { Button, Card, ErrorState, Input, Notice, PageHeader, Select, Skeleton, Table, Td, Th } from "@/components/ui";
import { api, qs } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime } from "@/lib/format";
import type { Page } from "@/lib/types";

type Row = { id: number; action: string; entity_type: string; entity_id: string | null; summary: string; actor: string; changes: Record<string, unknown>; ip_address: string | null; at: string };
const TYPES = ["", "mission", "observation", "event", "finding", "alert", "report", "comparison", "forecast", "data_source", "asset", "user", "organization", "assistant", "area", "feedback"];

export default function AuditPage() {
  const { can } = useAuth();
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [entityId, setEntityId] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const params = { action: action || undefined, entity_type: entityType || undefined, entity_id: entityId || undefined, limit: 50, offset };
  const q = useQuery({ queryKey: ["audit", params], queryFn: () => api.get<Page<Row>>("/audit", params), enabled: can("audit:view") });
  if (!can("audit:view")) return <Notice tone="info">The audit log requires the audit:view permission (Supervisor or Administrator).</Notice>;
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Traceability" title="Audit Log" subtitle="Append-only record of sign-ins, reviews, mission transitions, exports, settings changes and assistant queries. Secrets are redacted before storage."
        actions={<a href={`/api/audit/export${qs({ action: action || undefined, entity_type: entityType || undefined })}`} className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line-2 bg-panel-3 px-3 text-sm hover:bg-line-2"><Download className="size-3.5" /> Export CSV</a>} />
      <div className="flex flex-wrap gap-2">
        <Input aria-label="Action prefix" placeholder="Action prefix, e.g. mission." value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }} className="w-56" />
        <Select aria-label="Entity type" value={entityType} onChange={(e) => { setEntityType(e.target.value); setOffset(0); }} className="w-48">{TYPES.map((t) => <option key={t} value={t}>{t || "All entity types"}</option>)}</Select>
        <Input aria-label="Entity ID" placeholder="Entity ID" value={entityId} onChange={(e) => { setEntityId(e.target.value); setOffset(0); }} className="w-44" />
      </div>
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <Skeleton className="h-96" /> : (
        <Card bodyClassName="p-0">
          <Table>
            <thead><tr><Th>Time (UTC)</Th><Th>Actor</Th><Th>Action</Th><Th>Entity</Th><Th>Summary</Th><Th>IP</Th></tr></thead>
            <tbody>{q.data.items.map((r) => (
              <Fragment key={r.id}>
                <tr className="cursor-pointer hover:bg-panel-2" onClick={() => setOpen(open === r.id ? null : r.id)}>
                  <Td className="whitespace-nowrap tabular-nums text-muted">{fmtTime(r.at)}</Td><Td>{r.actor.split(" <")[0]}</Td>
                  <Td className="mono text-[11.5px] text-accent">{r.action}</Td><Td className="mono text-[11.5px]">{r.entity_type}{r.entity_id ? ` · ${r.entity_id}` : ""}</Td>
                  <Td className="max-w-lg">{r.summary}</Td><Td className="mono text-[11px] text-faint">{r.ip_address ?? "—"}</Td>
                </tr>
                {open === r.id && <tr><Td colSpan={6}><pre className="mono max-h-60 overflow-auto rounded bg-panel-2 p-2 text-[11px] text-muted">{JSON.stringify(r.changes, null, 2)}</pre></Td></tr>}
              </Fragment>
            ))}</tbody>
          </Table>
          <div className="flex items-center justify-between px-3 py-2 text-[12px] text-muted">
            <span>{q.data.total} records</span>
            <div className="flex gap-1"><Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</Button>
              <Button size="sm" variant="outline" disabled={offset + 50 >= q.data.total} onClick={() => setOffset(offset + 50)}>Next</Button></div>
          </div>
        </Card>
      )}
    </div>
  );
}
