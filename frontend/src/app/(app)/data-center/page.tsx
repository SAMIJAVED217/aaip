"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCompareArrows, Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import {
  Badge, Button, EmptyState, ErrorState, Field, Id, Input, KV, Loading, Modal, Notice, PageHeader, Select, SimBadge, Skeleton,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime } from "@/lib/format";
import type { Area, Asset, Source } from "@/lib/types";

type AssetDetail = Asset & { source_name: string | null; comparisons: { id: string; title: string }[]; observations: { id: string; title: string }[] };

export default function DataCenterPage() {
  const { can } = useAuth();
  const [areaId, setAreaId] = useState("");
  const [derived, setDerived] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const assets = useQuery({ queryKey: ["assets", areaId, derived], queryFn: () => api.get<Asset[]>("/assets", { area_id: areaId || undefined, include_derived: derived }) });
  const areaName = (id: string | null) => areas.data?.find((a) => a.id === id)?.name.split("—")[0].trim() ?? "Unassigned";

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Imagery" title="Aerial Data Center"
        subtitle="Upload, organise and inspect aerial imagery and metadata. Every file is hashed (SHA-256) on ingest so evidence can be verified later."
        actions={can("imagery:upload") && <Button variant="primary" onClick={() => setUploadOpen(true)}><Upload className="size-4" /> Upload imagery</Button>} />
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Filter by area" value={areaId} onChange={(e) => setAreaId(e.target.value)} className="w-64">
          <option value="">All areas</option>
          {areas.data?.filter((a) => a.kind === "monitored").map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
        <label className="flex items-center gap-1.5 text-[12.5px] text-muted"><input type="checkbox" className="accent-[#22d3ee]" checked={derived} onChange={(e) => setDerived(e.target.checked)} /> Include derived products (heatmaps, overlays)</label>
      </div>
      {assets.error ? <ErrorState error={assets.error} /> : !assets.data ? <Skeleton className="h-72" /> : assets.data.length === 0 ? (
        <EmptyState title="No imagery for this filter" hint="Upload PNG, JPEG, TIFF or WebP images up to the configured size limit." />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
          {assets.data.map((a) => (
            <button key={a.id} onClick={() => setSel(a.id)} className="group overflow-hidden rounded-lg border border-line bg-panel text-left hover:border-accent/60">
              <img src={a.thumb_url} alt={a.title} loading="lazy" className="aspect-[4/3] w-full bg-panel-3 object-cover group-hover:opacity-90" />
              <div className="space-y-1 p-2.5">
                <div className="truncate text-[13px] font-medium">{a.title}</div>
                <div className="flex flex-wrap items-center gap-1 text-[11px] text-muted">
                  <Id>{a.id}</Id> · {areaName(a.area_id)} · {fmtTime(a.captured_at)}
                </div>
                <div className="flex flex-wrap gap-1">
                  {a.is_synthetic && <SimBadge />}{a.kind === "derived" && <Badge tone="model">derived</Badge>}
                  {a.geo ? <Badge tone="info">geo-referenced</Badge> : a.location && <Badge tone="info">GPS</Badge>}{a.tags.includes("uploaded") && <Badge tone="accent">uploaded</Badge>}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
      {uploadOpen && <UploadDialog areas={areas.data ?? []} onClose={() => setUploadOpen(false)} />}
      {sel && <AssetDialog id={sel} all={assets.data ?? []} onClose={() => setSel(null)} />}
    </div>
  );
}

const stem = (f: File) => f.name.replace(/\.[^.]+$/, "").padEnd(3, "_").slice(0, 200);

function UploadDialog({ areas, onClose }: { areas: Area[]; onClose: () => void }) {
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources") });
  const [files, setFiles] = useState<File[]>([]);
  const [done, setDone] = useState(0);
  const [title, setTitle] = useState("");
  const [areaId, setAreaId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [captured, setCaptured] = useState("");
  const [geo, setGeo] = useState({ north: "", south: "", east: "", west: "" });
  const [err, setErr] = useState<string | null>(null);
  const up = useMutation({
    mutationFn: async () => {
      // one at a time; a retry after an error continues with the photos not yet uploaded
      const out: Asset[] = [];
      for (const f of files) {
        try {
          out.push(await send(f));
        } catch (e) {
          setFiles(files.slice(out.length));
          setDone(0);
          throw new Error(`${out.length ? `${out.length} uploaded. ` : ""}${f.name}: ${errorMessage(e)}`);
        }
        setDone(out.length);
      }
      return out;
    },
    onSuccess: (as) => {
      const located = as.filter((a) => a.location).length;
      toast.success(as.length === 1 ? `Uploaded ${as[0].id} (sha256 ${as[0].sha256.slice(0, 10)}…)${located ? " · on the map" : ""}` : `Uploaded ${as.length} photos · ${located} on the map`);
      onClose();
    },
    onError: (e) => setErr(errorMessage(e)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["assets"] }),
  });
  const send = (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("title", many ? stem(file) : title);
      if (areaId) fd.append("area_id", areaId);
      if (sourceId) fd.append("data_source_id", sourceId);
      if (captured) fd.append("captured_at", new Date(captured).toISOString());
      if (!many && Object.values(geo).some(Boolean)) Object.entries(geo).forEach(([k, v]) => fd.append(k, v));
      return api.upload<Asset>("/assets", fd);
  };
  const many = files.length > 1;
  const tooBig = files.filter((f) => f.size > 15 * 1024 * 1024);
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Upload aerial imagery" description="Only authorised imagery. PNG, JPEG, TIFF or WebP · max 15 MB · max 40 MP."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={up.isPending} disabled={!files.length || (!many && title.length < 3) || tooBig.length > 0} onClick={() => { setErr(null); up.mutate(); }}>{up.isPending && many ? `Uploaded ${done} of ${files.length}` : many ? `Upload ${files.length} photos` : "Upload"}</Button></>}>
      <div className="space-y-3">
        <Notice tone="info">GPS position and capture time are read from each photo when present. Values you enter here are used instead.</Notice>
        <Field label="Image file" required error={tooBig.length ? `Over 15 MB: ${tooBig.map((f) => f.name).join(", ")}` : undefined}>
          <Input type="file" multiple accept="image/png,image/jpeg,image/tiff,image/webp" onChange={(e) => { const fs = Array.from(e.target.files ?? []); setFiles(fs); if (!title && fs[0]) setTitle(stem(fs[0])); }} className="pt-1.5" />
        </Field>
        {many ? <p className="text-[12.5px] text-muted">{files.length} photos selected. File names become titles.</p> : <Field label="Title" required><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field>}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Area"><Select value={areaId} onChange={(e) => setAreaId(e.target.value)}><option value="">—</option>{areas.filter((a) => a.kind === "monitored").map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
          <Field label="Source"><Select value={sourceId} onChange={(e) => setSourceId(e.target.value)}><option value="">—</option>{sources.data?.filter((s) => ["drone_telemetry", "aerial_imagery", "fixed_camera"].includes(s.source_type)).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
          <Field label="Captured at (local)"><Input type="datetime-local" value={captured} onChange={(e) => setCaptured(e.target.value)} /></Field>
        </div>
        {!many && <details className="text-[12.5px]"><summary className="cursor-pointer text-muted">Optional geo-reference (north-up bounds, WGS84)</summary>
          <div className="mt-2 grid grid-cols-2 gap-2">
            {(["north", "south", "east", "west"] as const).map((k) => <Field key={k} label={k}><Input type="number" step="any" value={geo[k]} onChange={(e) => setGeo({ ...geo, [k]: e.target.value })} /></Field>)}
          </div>
          <p className="mt-1 text-faint">With bounds, detected changes get map locations and areas in m².</p>
        </details>}
        {err && <Notice tone="bad">{err}</Notice>}
      </div>
    </Modal>
  );
}

function AssetDialog({ id, all, onClose }: { id: string; all: Asset[]; onClose: () => void }) {
  const router = useRouter();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["asset", id], queryFn: () => api.get<AssetDetail>(`/assets/${id}`) });
  const [other, setOther] = useState("");
  const cmp = useMutation({
    mutationFn: () => api.post<{ id: string }>("/comparisons", { before_asset_id: id, after_asset_id: other }),
    onSuccess: (c) => { toast.success(`Comparison ${c.id} computed`); router.push(`/insights/comparisons/${c.id}`); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const a = q.data;
  const candidates = all.filter((x) => x.id !== id && x.kind !== "derived" && (!a?.area_id || x.area_id === a.area_id));
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={a?.title ?? "Image"} description={a ? `${a.id} · ${a.filename}` : undefined} wide>
      {q.error ? <ErrorState error={q.error} /> : !a ? <Loading /> : (
        <div className="grid gap-4 md:grid-cols-[1.3fr_1fr]">
          <a href={a.url} target="_blank" rel="noreferrer">
            <img src={a.url} alt={a.title} className="w-full rounded border border-line" />
          </a>
          <div className="space-y-3">
            <div className="flex flex-wrap gap-1">{a.is_synthetic && <SimBadge />}<Badge>{a.kind}</Badge>{a.geo && <Badge tone="info">geo-referenced</Badge>}</div>
            <KV className="text-[12px]" items={[
              ["Captured", a.captured_at ? fmtTime(a.captured_at) : a.capture_meta?.local_time ? `${a.capture_meta.local_time} (camera clock, time zone unknown)` : "—"],
              ["Position", a.location ? `${a.location.lat.toFixed(6)}, ${a.location.lon.toFixed(6)}${a.capture_meta?.used_from_file?.includes("location") ? " (from photo)" : ""}` : "—"],
              ["Camera", [a.capture_meta?.camera_make, a.capture_meta?.camera_model].filter(Boolean).join(" ") || "—"],
              ["Altitude", a.capture_meta?.relative_altitude_m != null ? `${a.capture_meta.relative_altitude_m} m above take-off` : a.capture_meta?.altitude_m != null ? `${a.capture_meta.altitude_m} m (GPS)` : "—"], ["Source", a.source_name ?? "—"], ["Size", `${a.width}×${a.height} px · ${(a.size_bytes / 1024).toFixed(0)} KB`],
              ["Type", a.content_type], ["SHA-256", <span key="h" className="mono break-all text-[10.5px]">{a.sha256}</span>],
              ["Ground sample", a.geo?.gsd_m ? `${a.geo.gsd_m} m/px` : "—"],
              ["Bounds", a.geo ? `N ${a.geo.north.toFixed(5)} S ${a.geo.south.toFixed(5)} E ${a.geo.east.toFixed(5)} W ${a.geo.west.toFixed(5)}` : "not geo-referenced"],
              ["Observations", a.observations.length ? a.observations.map((o) => o.id).join(", ") : "—"],
              ["Comparisons", a.comparisons.length ? a.comparisons.map((c) => c.id).join(", ") : "—"],
            ]} />
            {can("analysis:run") && a.kind !== "derived" && (
              <div className="space-y-2 rounded-md border border-line p-2.5">
                <div className="text-[12px] font-semibold">Compare with another image</div>
                <Select aria-label="Image to compare" value={other} onChange={(e) => setOther(e.target.value)}>
                  <option value="">Choose an image of the same area…</option>
                  {candidates.map((c) => <option key={c.id} value={c.id}>{fmtTime(c.captured_at)} — {c.title}</option>)}
                </Select>
                <Button size="sm" variant="primary" disabled={!other} loading={cmp.isPending} onClick={() => cmp.mutate()}><GitCompareArrows className="size-3.5" /> Run change detection</Button>
                <p className="text-[11px] text-faint">Earlier capture is automatically used as “before”.</p>
              </div>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
