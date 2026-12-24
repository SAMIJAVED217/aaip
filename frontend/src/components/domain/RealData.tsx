"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, Copy, FileUp, KeyRound } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Field, Input, KV, Modal, Notice, Select } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtTime, titleCase } from "@/lib/format";
import type { Area, Asset, Source } from "@/lib/types";

export type FrameInfo = { captured_at: string; width: number; height: number; size_bytes: number; sha256: string };
type Preview = {
  valid_rows: number; invalid_rows: number; errors: { row: number; message: string }[];
  first_recorded_at: string | null; last_recorded_at: string | null;
};

const TYPES = [
  ["weather", "Weather station"], ["environmental_sensor", "Environmental sensor (soil, tide, vibration…)"],
  ["drone_telemetry", "Drone position / flight log"], ["fixed_camera", "Fixed camera"], ["aerial_imagery", "Drone camera feed"],
];

const EXAMPLES: Record<string, object> = {
  weather: { temp_c: 21.5, wind_mps: 4.2 },
  environmental_sensor: { vibration_mm_s: 2.4 },
  drone_telemetry: { callsign: "DRONE-1", battery_pct: 81, alt_m: 60 },
};

export function ConnectDevice({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const [f, setF] = useState({ name: "", type: "weather", interval: "300", area: "", lat: "", lon: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const create = useMutation({
    mutationFn: () => api.post<{ source: Source; device_key: string }>("/sources", {
      name: f.name.trim(), source_type: f.type, expected_interval_s: Number(f.interval), area_id: f.area || null,
      lat: f.lat === "" ? null : Number(f.lat), lon: f.lon === "" ? null : Number(f.lon),
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sources"] }),
    onError: (e) => setErr(errorMessage(e)),
  });
  if (create.data) return <KeyDialog source={create.data.source} deviceKey={create.data.device_key} onClose={onClose} />;
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Connect real data"
      description="Register a sensor, drone log or camera. AAIP only receives data; it never sends commands to a device."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" loading={create.isPending} disabled={f.name.trim().length < 3} onClick={() => create.mutate()}>Create source</Button></>}>
      <div className="space-y-3">
        <Field label="Name" required><Input value={f.name} onChange={set("name")} placeholder="e.g. Roof weather station" /></Field>
        <Field label="What is it?"><Select value={f.type} onChange={set("type")}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Sends data every (seconds)" hint="Used to warn you when data stops arriving"><Input type="number" min={10} value={f.interval} onChange={set("interval")} /></Field>
          <Field label="Area"><Select value={f.area} onChange={set("area")}><option value="">—</option>
            {areas.data?.filter((a) => a.kind === "monitored").map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
          <Field label="Latitude (optional)"><Input type="number" step="any" value={f.lat} onChange={set("lat")} /></Field>
          <Field label="Longitude (optional)"><Input type="number" step="any" value={f.lon} onChange={set("lon")} /></Field>
        </div>
        {err && <Notice tone="bad">{err}</Notice>}
      </div>
    </Modal>
  );
}

function KeyDialog({ source, deviceKey, onClose }: { source: Source; deviceKey: string; onClose: () => void }) {
  const camera = ["fixed_camera", "aerial_imagery"].includes(source.source_type);
  const base = `${window.location.origin}/api/ingest/${source.id}`;
  const reading = {
    recorded_at: new Date().toISOString(), values: EXAMPLES[source.source_type],
    ...(source.source_type === "drone_telemetry" ? { lat: 30.0, lon: -140.0 } : {}),
  };
  const example = camera
    ? `POST ${base}/frame\nX-Device-Key: <key>\nContent-Type: image/jpeg\n\n<JPEG image>`
    : `POST ${base}/readings\nX-Device-Key: <key>\nContent-Type: application/json\n\n${JSON.stringify({ readings: [reading] }, null, 2)}`;
  const copy = async (text: string) => {
    try { await navigator.clipboard.writeText(text); toast.success("Copied"); } catch { toast.error("Could not copy; select the text instead"); }
  };
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Device key" description={`${source.name} · ${source.id}`} wide
      footer={<Button variant="primary" onClick={onClose}>I have saved the key</Button>}>
      <div className="space-y-3">
        <Notice>This key is shown only once. Anyone who has it can send data as this source. If it is lost or leaked, replace it from the source&apos;s details.</Notice>
        <div className="flex items-center gap-2">
          <code data-testid="device-key" className="mono flex-1 break-all rounded border border-line bg-panel-2 p-2 text-[12px]">{deviceKey}</code>
          <Button variant="outline" onClick={() => copy(deviceKey)}><Copy className="size-3.5" /> Copy</Button>
        </div>
        <div>
          <h4 className="mb-1 text-[12px] font-semibold">How the device sends data</h4>
          <pre className="overflow-x-auto rounded border border-line bg-panel-2 p-2 text-[11.5px]">{example}</pre>
        </div>
        <p className="text-[12px] text-muted">
          {camera ? "For a video stream, use tools/camera_bridge.py. It sends a snapshot every few seconds." : "You can also import a CSV file from this source's details."} Full instructions are in docs/REAL_DATA.md.
        </p>
      </div>
    </Modal>
  );
}

/** Controls shown in the source details for sources that receive real data. */
export function DevicePanel({ source, kinds, frame }: { source: Source; kinds: string[]; frame: FrameInfo | null }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [importing, setImporting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const rotate = useMutation({
    mutationFn: () => api.post<{ device_key: string }>(`/sources/${source.id}/device-key`),
    onSuccess: () => { setConfirming(false); qc.invalidateQueries({ queryKey: ["source", source.id] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const save = useMutation({
    mutationFn: () => api.post<Asset>(`/sources/${source.id}/frame/save`),
    onSuccess: (a) => { toast.success(`Saved as ${a.id} in the Aerial Data Center`); qc.invalidateQueries({ queryKey: ["assets"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <div className="space-y-3 rounded-md border border-line p-3">
      <h4 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Real data</h4>
      {frame && (
        <div className="space-y-1.5">
          <img src={`/api/sources/${source.id}/frame?v=${frame.sha256.slice(0, 16)}`} alt={`Latest frame from ${source.name}`} className="max-h-96 w-full rounded border border-line bg-panel-3 object-contain" />
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-muted">
            <span>Snapshot taken {ago(frame.captured_at)} ({fmtTime(frame.captured_at)}). Checks for a new one every 5 s.</span>
            {can("imagery:upload") && <Button size="sm" variant="outline" loading={save.isPending} onClick={() => save.mutate()}><Camera className="size-3.5" /> Save as evidence</Button>}
          </div>
        </div>
      )}
      {!frame && !source.last_success_at && <p className="text-[12.5px] text-muted">Waiting for the first data from this source.</p>}
      {can("source:manage") && (
        <div className="flex flex-wrap items-center gap-2">
          {kinds.length > 0 && <Button size="sm" variant="outline" onClick={() => setImporting(true)}><FileUp className="size-3.5" /> Import CSV</Button>}
          {confirming ? (
            <><span className="text-[12px]">The current key will stop working.</span>
              <Button size="sm" variant="primary" loading={rotate.isPending} onClick={() => rotate.mutate()}>Replace key</Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button></>
          ) : <Button size="sm" variant="outline" onClick={() => setConfirming(true)}><KeyRound className="size-3.5" /> New device key</Button>}
        </div>
      )}
      {rotate.data && <KeyDialog source={source} deviceKey={rotate.data.device_key} onClose={() => rotate.reset()} />}
      {importing && <ImportCsv source={source} kinds={kinds} onClose={() => setImporting(false)} />}
    </div>
  );
}

function ImportCsv({ source, kinds, onClose }: { source: Source; kinds: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState(kinds[0]);
  const [callsign, setCallsign] = useState("");
  const [tz, setTz] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  const [err, setErr] = useState<string | null>(null);
  const send = <T,>(dry: boolean) => {
    const fd = new FormData();
    fd.append("file", file!);
    fd.append("kind", kind);
    fd.append("timezone", tz);
    if (kind === "drone_position" && callsign.trim()) fd.append("callsign", callsign.trim());
    fd.append("dry_run", String(dry));
    fd.append("skip_invalid", String(!dry));
    return api.upload<T>(`/sources/${source.id}/import`, fd);
  };
  const check = useMutation({ mutationFn: () => send<Preview>(true), onMutate: () => setErr(null), onError: (e) => setErr(errorMessage(e)) });
  const run = useMutation({
    mutationFn: () => send<{ accepted: number; duplicates: number }>(false),
    onSuccess: (r) => {
      toast.success(`Imported ${r.accepted} reading(s)${r.duplicates ? `, skipped ${r.duplicates} already stored` : ""}`);
      ["sources", "source", "map-features", "timeline"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      onClose();
    },
    onError: (e) => setErr(errorMessage(e)),
  });
  // any change makes an earlier check out of date
  const change = <T,>(fn: (v: T) => void) => (v: T) => { fn(v); check.reset(); setErr(null); };
  const p = check.data;
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Import CSV" description={`Into ${source.name}. The first row must contain column names, including a time column.`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button>
        {p?.valid_rows ? <Button variant="primary" loading={run.isPending} onClick={() => run.mutate()}>Import {p.valid_rows} row(s)</Button>
          : <Button variant="primary" loading={check.isPending} disabled={!file} onClick={() => check.mutate()}>Check file</Button>}</>}>
      <div className="space-y-3">
        <Field label="CSV file" required><Input type="file" accept=".csv,text/csv" className="pt-1.5" onChange={(e) => change(setFile)(e.target.files?.[0] ?? null)} /></Field>
        {kinds.length > 1 && <Field label="Type of data"><Select value={kind} onChange={(e) => change(setKind)(e.target.value)}>{kinds.map((k) => <option key={k} value={k}>{titleCase(k)}</option>)}</Select></Field>}
        {kind === "drone_position" && <Field label="Drone name" hint="Used when the file has no callsign column"><Input value={callsign} onChange={(e) => change(setCallsign)(e.target.value)} placeholder="e.g. DRONE-1" /></Field>}
        <Field label="Time zone" hint="Used only for times that don't include one"><Input value={tz} onChange={(e) => change(setTz)(e.target.value)} /></Field>
        {p && (
          <div className="space-y-2">
            <KV items={[["Ready to import", `${p.valid_rows} row(s)`], ["Cannot be used", `${p.invalid_rows} row(s)`],
              ["Period", p.first_recorded_at ? `${fmtTime(p.first_recorded_at)} to ${fmtTime(p.last_recorded_at)}` : "—"]]} />
            {p.errors.length > 0 && <Notice>
              <ul>{p.errors.slice(0, 6).map((e) => <li key={e.row}>Row {e.row}: {e.message}</li>)}</ul>
              {p.valid_rows > 0 && <p className="mt-1">Importing now will skip these rows.</p>}
            </Notice>}
          </div>
        )}
        {err && <Notice tone="bad">{err}</Notice>}
      </div>
    </Modal>
  );
}
