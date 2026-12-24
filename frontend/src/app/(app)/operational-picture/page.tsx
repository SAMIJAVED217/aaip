"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, GitCompareArrows, Search, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { LayerControls, MapLegend, OpsMap } from "@/components/map/OpsMap";
import { DEFAULT_LAYERS, type MapConfig, type MapData, type MapLayers, type Selection } from "@/components/map/types";
import { CompareObservations, EventSummary, ObservationSummary, SourceSummary } from "@/components/domain/panels";
import { Timeline, type Gap } from "@/components/domain/Timeline";
import { Badge, Button, Card, EmptyState, ErrorState, Input, KV, PageHeader, Select, SimBadge, Skeleton } from "@/components/ui";
import { api, qs } from "@/lib/api";
import { ago, CATEGORY_COLORS, titleCase } from "@/lib/format";
import type { Observation, Source } from "@/lib/types";

const WINDOWS = [["6", "Last 6 h"], ["24", "Last 24 h"], ["72", "Last 72 h"], ["168", "Last 7 days"]];
const CATS = ["flooding", "fire_smoke", "thermal_anomaly", "blocked_access", "infrastructure_damage", "construction_change",
  "vegetation_terrain", "environmental_reading", "sensor_anomaly", "routine_inspection", "other"];
const STATUSES = ["New", "Under Review", "Verified", "Conflicting", "Dismissed"];

export default function OperationalPicturePage() {
  return <Suspense><OperationalPicture /></Suspense>;
}

function OperationalPicture() {
  const linkedArea = useSearchParams().get("area") ?? "";
  const [hours, setHours] = useState("72");
  const [cats, setCats] = useState<string[]>([]);
  const [statuses, setStatuses] = useState<string[]>([]);
  const [sourceIds, setSourceIds] = useState<string[]>([]);
  const [areaId, setAreaId] = useState(linkedArea);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [layers, setLayers] = useState<MapLayers>(DEFAULT_LAYERS);
  const [selected, setSelected] = useState<Selection | null>(linkedArea ? { type: "area", id: linkedArea } : null);
  const [pinned, setPinned] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);

  const [windowEnd] = useState(() => Date.now());
  const range = useMemo(() => {
    const end = new Date(windowEnd + 5 * 60e3);
    const start = new Date(windowEnd - Number(hours) * 3600e3);
    return { start: start.toISOString(), end: end.toISOString() };
  }, [hours, windowEnd]);
  const filters = { ...range, categories: cats, statuses, source_ids: sourceIds, area_id: areaId || undefined, q: q || undefined };

  const cfg = useQuery({ queryKey: ["map-config"], queryFn: () => api.get<MapConfig>("/map/config"), staleTime: Infinity });
  const feats = useQuery({ queryKey: ["map-features", filters], queryFn: () => api.get<MapData>("/map/features", filters), refetchInterval: 15_000 });
  const tl = useQuery({
    queryKey: ["timeline", filters],
    queryFn: () => api.get<{ start: string; end: string; items: Observation[]; gaps: Gap[] }>("/timeline", {
      start: range.start, end: range.end, categories: cats, statuses, source_ids: sourceIds, area_id: areaId || undefined }),
    refetchInterval: 30_000,
  });
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources") });

  const select = (s: Selection, shift = false) => {
    if (shift && s.type === "observation") {
      setPinned((p) => (p.includes(s.id) ? p.filter((x) => x !== s.id) : [...p.slice(-1), s.id]));
      return;
    }
    setSelected(s);
  };
  const toggle = (arr: string[], v: string, set: (x: string[]) => void) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  const timelineObs = (tl.data?.items ?? []).filter((o) => !q || [o.id, o.title, o.source_name, o.event_id].join(" ").toLowerCase().includes(q.toLowerCase()));
  const drone = selected?.type === "drone" ? feats.data?.drones.find((d) => d.callsign === selected.id) : null;
  const area = selected?.type === "area" ? feats.data?.areas.find((a) => a.id === selected.id) : null;

  return (
    <div className="space-y-3">
      <PageHeader eyebrow="Module A · Unified dashboard" title="Operational Picture"
        subtitle="Map, layers and timeline share the same filters. Selecting on either selects on both."
        actions={<>
          {feats.data?.sources.some((s) => s.is_simulated) && <SimBadge />}
          <a className="inline-flex h-9 items-center gap-1.5 rounded-md border border-line-2 bg-panel-3 px-3 text-sm hover:bg-line-2"
            href={`/api/timeline/export${qs({ format: "csv", start: range.start, end: range.end, categories: cats, statuses, source_ids: sourceIds, area_id: areaId || undefined })}`}>
            <Download className="size-3.5" /> Export history (CSV)
          </a>
        </>} />

      <div className="grid gap-3 xl:grid-cols-[260px_1fr_340px]">
        {/* filters */}
        <Card title="Filters & layers" bodyClassName="space-y-3">
          <form onSubmit={(e) => { e.preventDefault(); setQ(search.trim()); }} className="flex gap-1.5">
            <div className="relative flex-1">
              <Search className="absolute left-2 top-2.5 size-3.5 text-faint" />
              <Input aria-label="Search" placeholder="ID, title, source, event…" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-7" />
            </div>
            <Button type="submit" size="md">Go</Button>
          </form>
          {q && <Badge tone="accent">search: {q} <button aria-label="Clear search" onClick={() => { setQ(""); setSearch(""); }}><X className="size-3" /></button></Badge>}
          <div className="grid grid-cols-1 gap-2">
            <Select aria-label="Time window" value={hours} onChange={(e) => setHours(e.target.value)}>
              {WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
            <Select aria-label="Monitored area" value={areaId} onChange={(e) => setAreaId(e.target.value)}>
              <option value="">All areas</option>
              {feats.data?.areas.map((a) => <option key={a.id} value={a.id}>{a.name.split("—")[0].trim()}</option>)}
            </Select>
          </div>
          <FilterGroup label="Event category">
            {CATS.map((c) => (
              <Chip key={c} active={cats.includes(c)} onClick={() => toggle(cats, c, setCats)} color={CATEGORY_COLORS[c]}>{titleCase(c)}</Chip>
            ))}
          </FilterGroup>
          <FilterGroup label="Verification status">
            {STATUSES.map((s) => <Chip key={s} active={statuses.includes(s)} onClick={() => toggle(statuses, s, setStatuses)}>{s}</Chip>)}
          </FilterGroup>
          <FilterGroup label="Source">
            {sources.data?.filter((s) => s.observation_count).map((s) => (
              <Chip key={s.id} active={sourceIds.includes(s.id)} onClick={() => toggle(sourceIds, s.id, setSourceIds)}>{s.name.split(" (")[0]}</Chip>
            ))}
          </FilterGroup>
          {(cats.length || statuses.length || sourceIds.length || areaId) ? (
            <Button size="sm" variant="ghost" onClick={() => { setCats([]); setStatuses([]); setSourceIds([]); setAreaId(""); }}>Clear filters</Button>
          ) : null}
          <div className="border-t border-line pt-3"><LayerControls layers={layers} onChange={setLayers} /></div>
          <div className="border-t border-line pt-3"><MapLegend /></div>
          {cfg.data && <p className="text-[11px] leading-snug text-faint">{cfg.data.note}</p>}
        </Card>

        {/* map */}
        <div className="min-w-0 space-y-3">
          <Card bodyClassName="p-1.5">
            {feats.error ? <ErrorState error={feats.error} retry={() => feats.refetch()} /> : cfg.data ? (
              <OpsMap config={cfg.data} data={feats.data} layers={layers} selected={selected} onSelect={(s) => select(s)} height={560} />
            ) : <Skeleton className="h-[560px]" />}
            <div className="flex flex-wrap items-center gap-3 px-2 py-1.5 text-[11.5px] text-muted">
              <span>{feats.data?.observations.length ?? 0} observations · {feats.data?.events.length ?? 0} events in view</span>
              {feats.isFetching && <span className="text-accent">updating…</span>}
            </div>
          </Card>
          <Card title="Intelligence timeline" subtitle="Synchronised with the map · gaps show periods with no data from continuous sources"
            actions={pinned.length > 0 && (
              <>
                <span className="text-[11.5px] text-muted">Pinned: {pinned.join(", ")}</span>
                <Button size="sm" variant="primary" disabled={pinned.length < 2} onClick={() => setCompareOpen(true)}>
                  <GitCompareArrows className="size-3.5" /> Compare
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setPinned([])}>Clear</Button>
              </>
            )}>
            {tl.error ? <ErrorState error={tl.error} /> : !tl.data ? <Skeleton className="h-28" /> : (
              <Timeline start={tl.data.start} end={tl.data.end} observations={timelineObs} events={feats.data?.events ?? []}
                gaps={tl.data.gaps} selectedId={selected?.id} pinned={pinned}
                onSelect={(type, id, shift) => select({ type, id }, shift)} />
            )}
            <TimelineShiftHelper onPick={(id) => select({ type: "observation", id }, true)} items={timelineObs} pinned={pinned} />
          </Card>
        </div>

        {/* detail */}
        <Card title="Selected record" bodyClassName="min-h-[200px]">
          {!selected ? (
            <EmptyState title="Nothing selected" hint="Click a marker on the map or a dot on the timeline. Pin two observations to compare them." />
          ) : selected.type === "observation" ? (
            <div className="space-y-2">
              <ObservationSummary id={selected.id} />
              <Button size="sm" variant="outline" onClick={() => select(selected, true)}>
                {pinned.includes(selected.id) ? "Unpin from compare" : "Pin for comparison"}
              </Button>
            </div>
          ) : selected.type === "event" ? <EventSummary id={selected.id} />
            : selected.type === "source" ? <SourceSummary id={selected.id} />
            : drone ? (
              <div className="space-y-2">
                <h3 className="text-[15px] font-semibold">{drone.callsign} {drone.simulated ? <SimBadge /> : <Badge tone="ok">real</Badge>}</h3>
                <KV items={[["State", titleCase(drone.state)], ["Battery", drone.battery_pct != null ? `${drone.battery_pct}%` : "—"],
                  ["Mission", drone.mission_id ?? "—"], ["Progress", drone.progress !== undefined ? `${Math.round(drone.progress * 100)}%` : "—"],
                  ["Telemetry", `${ago(drone.recorded_at)} (${drone.simulated ? "simulated adapter" : "connected device"})`]]} />
                <p className="text-[11.5px] text-muted">{drone.simulated ? "Positions come from the mission simulator. No real aircraft is connected." : "Position reported by a connected device or imported log. AAIP cannot control the aircraft."}</p>
              </div>
            ) : area ? (
              <div className="space-y-2">
                <h3 className="text-[15px] font-semibold">{area.name}</h3>
                <p className="text-[13px] text-muted">{area.description}</p>
                <KV items={[["Sectors", area.sectors.map((s) => s.name).join(", ")], ["Scheduled observation", area.observation_schedule_hours ? `every ${area.observation_schedule_hours} h` : "—"], ["Fictional", area.is_fictional ? "yes" : "no"]]} />
                <Button size="sm" onClick={() => setAreaId(area.id)}>Filter to this area</Button>
              </div>
            ) : null}
        </Card>
      </div>
      <CompareObservations ids={pinned} open={compareOpen} onOpenChange={setCompareOpen} />
    </div>
  );
}

function TimelineShiftHelper({ items, pinned, onPick }: { items: Observation[]; pinned: string[]; onPick: (id: string) => void }) {
  return (
    <details className="mt-2 text-[12px]">
      <summary className="cursor-pointer text-muted hover:text-ink">List view ({items.length}) — pin observations for comparison</summary>
      <ul className="mt-1.5 max-h-56 divide-y divide-line overflow-y-auto">
        {items.slice().reverse().map((o) => (
          <li key={o.id} className="flex items-center gap-2 py-1">
            <input type="checkbox" aria-label={`Pin ${o.id}`} checked={pinned.includes(o.id)} onChange={() => onPick(o.id)} className="accent-[#22d3ee]" />
            <span className="mono text-[11px] text-accent">{o.id}</span>
            <span className="truncate">{o.title}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function FilterGroup({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</div>
      <div className="flex flex-wrap gap-1">{children}</div>
    </div>
  );
}

function Chip({ active, onClick, children, color }: { active: boolean; onClick: () => void; children: React.ReactNode; color?: string }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] transition-colors ${active ? "border-accent bg-accent/15 text-ink" : "border-line-2 text-muted hover:text-ink"}`}>
      {color && <span className="inline-block size-2 rounded-full" style={{ background: color }} />}
      {children}
    </button>
  );
}
