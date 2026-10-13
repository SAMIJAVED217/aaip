"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Button, Field, Input, Modal, Notice, Select, Textarea } from "@/components/ui";
import { api, ApiError, errorMessage } from "@/lib/api";
import { toLocalInput } from "@/lib/format";
import type { Area, Asset, Observation, Source } from "@/lib/types";

const schema = z.object({
  data_source_id: z.string().min(1, "Choose a source"),
  category: z.string().min(1),
  title: z.string().min(5, "At least 5 characters").max(300),
  description: z.string().max(5000).optional(),
  area_id: z.string().optional(),
  lat: z.coerce.number().min(-90).max(90),
  lon: z.coerce.number().min(-180).max(180),
  observed_at: z.string().min(1),
  information_class: z.enum(["observed_fact", "model_interpretation", "unverified_report"]),
  assertion: z.enum(["present", "absent", "unknown"]),
  // empty input means "no confidence provided" (not 0)
  confidence: z.preprocess((v) => (v === "" || v === null || v === undefined ? undefined : v), z.coerce.number().min(0).max(1).optional()),
  confidence_method: z.string().max(120).optional(),
  asset_id: z.string().optional(),
  link_to_event: z.boolean(),
}).refine((v) => v.confidence === undefined || !!v.confidence_method, {
  message: "Say how the confidence value was produced", path: ["confidence_method"],
});
type Form = z.infer<typeof schema>;

const CATS: Record<string, string> = {
  flooding: "Flooding and standing water", fire_smoke: "Fire and smoke indicators", thermal_anomaly: "Thermal anomaly",
  blocked_access: "Blocked access route", infrastructure_damage: "Infrastructure appearance / visible damage",
  construction_change: "Construction or structural change", vegetation_terrain: "Vegetation and terrain change",
  environmental_reading: "Environmental reading", sensor_anomaly: "Sensor anomaly", routine_inspection: "Routine inspection",
  other: "Other visible change requiring human review",
};

export function NewObservationDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources"), enabled: open });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas"), enabled: open });
  const assets = useQuery({ queryKey: ["assets", "", false], queryFn: () => api.get<Asset[]>("/assets"), enabled: open });
  const [err, setErr] = useState<string | null>(null);
  const { register, handleSubmit, setValue, control, formState: { errors, isSubmitting } } = useForm<Form>({
    resolver: zodResolver(schema) as never,
    defaultValues: { data_source_id: "SRC-FIELD", category: "other", title: "", description: "", area_id: "", lat: 30, lon: -140,
      observed_at: toLocalInput(new Date()), information_class: "unverified_report", assertion: "present", confidence: "",
      confidence_method: "", asset_id: "", link_to_event: true } as unknown as Form,
  });
  const sourceId = useWatch({ control, name: "data_source_id" });
  // options arrive asynchronously; re-apply the intended default once they exist
  useEffect(() => {
    if (sources.data?.length) setValue("data_source_id", sources.data.some((s) => s.id === sourceId) ? sourceId : "SRC-FIELD");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sources.data]);
  const src = sources.data?.find((s) => s.id === sourceId);
  const humanSource = src && ["human_report", "external_incident"].includes(src.source_type);

  const applyAreaCentre = (id: string) => {
    const a = areas.data?.find((x) => x.id === id);
    if (!a) return;
    const ring = a.boundary.coordinates[0];
    setValue("lat", Number((ring.reduce((s, c) => s + c[1], 0) / ring.length).toFixed(6)));
    setValue("lon", Number((ring.reduce((s, c) => s + c[0], 0) / ring.length).toFixed(6)));
  };

  const submit = handleSubmit(async (f) => {
    setErr(null);
    try {
      const o = await api.post<Observation & { event_link: { event_id: string; relation: string; conflict: boolean; created?: boolean } | null;
        duplicate: { duplicate_of: string; score: number } | null; notes: string[] }>("/observations", {
        ...f, observed_at: new Date(f.observed_at).toISOString(), area_id: f.area_id || undefined,
        confidence: f.confidence, confidence_method: f.confidence_method || undefined,
        asset_ids: f.asset_id ? [f.asset_id] : [],
      });
      const msg = [`Observation ${o.id} created`];
      if (o.event_link?.conflict) msg.push(`CONFLICTS with ${o.event_link.event_id}`);
      else if (o.event_link) msg.push(`${o.event_link.created ? "new event" : "linked to"} ${o.event_link.event_id}`);
      if (o.duplicate) msg.push(`flagged as possible duplicate of ${o.duplicate.duplicate_of}`);
      (o.event_link?.conflict || o.duplicate ? toast.warning : toast.success)(msg.join(" · "));
      o.notes.forEach((n) => toast.info(n));
      qc.invalidateQueries();
      onOpenChange(false);
      router.push(`/observations/${o.id}`);
    } catch (e) {
      setErr(e instanceof ApiError ? errorMessage(e) : String(e));
    }
  });

  return (
    <Modal open={open} onOpenChange={onOpenChange} title="New observation" wide
      description="Duplicate detection and event matching run automatically; conflicts are flagged, never auto-resolved."
      footer={<><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" loading={isSubmitting} onClick={submit}>Create observation</Button></>}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={submit} noValidate>
        <Field label="Source" required error={errors.data_source_id?.message}>
          <Select {...register("data_source_id")}>{sources.data?.filter((s) => s.config_status === "configured").map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>
        </Field>
        <Field label="Category" required><Select {...register("category")}>{Object.entries(CATS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <div className="sm:col-span-2"><Field label="Title" required error={errors.title?.message}><Input {...register("title")} /></Field></div>
        <div className="sm:col-span-2"><Field label="Description"><Textarea {...register("description")} /></Field></div>
        <Field label="Area (optional — auto-detected from location)">
          <Select {...register("area_id", { onChange: (e) => applyAreaCentre(e.target.value) })}><option value="">Auto-detect</option>{areas.data?.filter((a) => a.kind === "monitored").map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select>
        </Field>
        <Field label="Observed at (local)" required><Input type="datetime-local" {...register("observed_at")} /></Field>
        <Field label="Latitude" required error={errors.lat?.message}><Input type="number" step="any" {...register("lat")} /></Field>
        <Field label="Longitude" required error={errors.lon?.message}><Input type="number" step="any" {...register("lon")} /></Field>
        <Field label="Information class" hint={humanSource ? "Human/external reports are stored as unverified until reviewed." : undefined}>
          <Select {...register("information_class")}><option value="unverified_report">Unverified report</option><option value="observed_fact">Observed fact (direct record)</option><option value="model_interpretation">Model-generated interpretation</option></Select>
        </Field>
        <Field label="Assertion" hint="'Absent' records that something was looked for and NOT seen — used for conflict detection.">
          <Select {...register("assertion")}><option value="present">Present — condition observed</option><option value="absent">Absent — condition not observed</option><option value="unknown">Unknown</option></Select>
        </Field>
        <Field label="Confidence 0–1 (only if a method provides one)" error={errors.confidence?.message as string | undefined}><Input type="number" step="0.01" {...register("confidence")} /></Field>
        <Field label="Confidence method" error={errors.confidence_method?.message}><Input {...register("confidence_method")} placeholder="e.g. calibrated detector v2" /></Field>
        <Field label="Attach image (optional)"><Select {...register("asset_id")}><option value="">None</option>{assets.data?.map((a) => <option key={a.id} value={a.id}>{a.id} — {a.title}</option>)}</Select></Field>
        <label className="flex items-center gap-2 self-end pb-2 text-[13px]"><input type="checkbox" className="accent-[#22d3ee]" {...register("link_to_event")} /> Link to matching event (or create one)</label>
        {err && <div className="sm:col-span-2"><Notice tone="bad">{err}</Notice></div>}
      </form>
    </Modal>
  );
}
