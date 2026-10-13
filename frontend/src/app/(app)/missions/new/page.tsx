"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, ChevronRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useForm, useWatch, type FieldPath } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { OpsMap } from "@/components/map/OpsMap";
import { DEFAULT_LAYERS, type MapConfig, type MapData } from "@/components/map/types";
import { Button, Card, Field, Input, KV, Notice, PageHeader, Select, Textarea } from "@/components/ui";
import { api, ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, cn, toLocalInput } from "@/lib/format";
import type { Aircraft, Area, MissionDetail, Source } from "@/lib/types";

const schema = z.object({
  name: z.string().min(3, "At least 3 characters").max(200),
  description: z.string().max(4000).optional(),
  objective_type: z.enum(["infrastructure_inspection", "environmental_monitoring", "emergency_response", "protective_monitoring"]),
  objective: z.string().min(10, "Describe the authorised objective (≥10 characters)").max(4000),
  area_id: z.string().min(1, "Choose a monitored area"),
  planned_start: z.string().min(1, "Choose a planned start").refine((v) => !Number.isNaN(new Date(v).getTime()), "Invalid date"),
  aircraft_id: z.string().min(1, "Choose an aircraft profile"),
  data_source_id: z.string().optional(),
  max_flight_minutes: z.coerce.number().min(1).max(600),
  battery_reserve_pct: z.coerce.number().min(10, "Reserve must be ≥10 %").max(80),
  max_wind_mps: z.coerce.number().min(1).max(40),
  altitude_m: z.coerce.number().min(10).max(400),
  sidelap_pct: z.coerce.number().min(0).max(90),
  no_precipitation: z.boolean(),
  required_coverage_pct: z.coerce.number().min(10).max(100),
  reviewer_id: z.string().min(1, "A human reviewer is required"),
});
type Form = z.infer<typeof schema>;

const STEPS: { title: string; fields: FieldPath<Form>[] }[] = [
  { title: "Objective", fields: ["name", "description", "objective_type", "objective"] },
  { title: "Area & time", fields: ["area_id", "planned_start"] },
  { title: "Aircraft & data source", fields: ["aircraft_id", "data_source_id"] },
  { title: "Constraints & restrictions", fields: ["max_flight_minutes", "battery_reserve_pct", "max_wind_mps", "altitude_m", "sidelap_pct", "no_precipitation", "required_coverage_pct"] },
  { title: "Review & approval", fields: ["reviewer_id"] },
];

const OBJECTIVES: Record<string, string> = {
  infrastructure_inspection: "Infrastructure inspection",
  environmental_monitoring: "Environmental monitoring",
  emergency_response: "Emergency-response support",
  protective_monitoring: "Protective monitoring of own facility",
};

export default function NewMissionPage() {
  const router = useRouter();
  const { me } = useAuth();
  const [step, setStep] = useState(0);
  const [serverError, setServerError] = useState<string | null>(null);
  const [defaultStart] = useState(() => toLocalInput(new Date(Date.now() + 2 * 3600e3)));
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api.get<Area[]>("/areas") });
  const aircraft = useQuery({ queryKey: ["aircraft"], queryFn: () => api.get<Aircraft[]>("/aircraft") });
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<Source[]>("/sources") });
  const meta = useQuery({ queryKey: ["mission-meta"], queryFn: () => api.get<{ reviewers: { id: string; full_name: string; role: string }[] }>("/missions/meta") });
  const cfg = useQuery({ queryKey: ["map-config"], queryFn: () => api.get<MapConfig>("/map/config"), staleTime: Infinity });
  const feats = useQuery({ queryKey: ["map-features", "wizard"], queryFn: () => api.get<MapData>("/map/features") });

  const form = useForm<Form>({
    resolver: zodResolver(schema) as never,
    mode: "onTouched",
    defaultValues: {
      name: "", description: "", objective_type: "infrastructure_inspection", objective: "", area_id: "",
      planned_start: defaultStart, aircraft_id: "", data_source_id: "",
      max_flight_minutes: 30, battery_reserve_pct: 25, max_wind_mps: 10, altitude_m: 60, sidelap_pct: 30,
      no_precipitation: true, required_coverage_pct: 90, reviewer_id: "",
    },
  });
  const { register, formState: { errors }, setError } = form;
  const v = useWatch({ control: form.control }) as Form;
  const ac = aircraft.data?.find((a) => a.id === v.aircraft_id);
  const area = areas.data?.find((a) => a.id === v.area_id);
  const wx = sources.data?.find((s) => s.source_type === "weather");
  const reviewers = (meta.data?.reviewers ?? []).filter((r) => r.id !== me?.user.id);
  const monitored = useMemo(() => areas.data?.filter((a) => a.kind === "monitored") ?? [], [areas.data]);
  const restricted = areas.data?.filter((a) => a.kind === "restricted") ?? [];

  const next = async () => {
    const ok = await form.trigger(STEPS[step].fields);
    if (ok) setStep((s) => Math.min(s + 1, STEPS.length - 1));
  };

  const submit = form.handleSubmit(async (f) => {
    setServerError(null);
    try {
      const m = await api.post<MissionDetail>("/missions", {
        name: f.name, description: f.description, objective_type: f.objective_type, objective: f.objective, area_id: f.area_id,
        planned_start: new Date(f.planned_start).toISOString(), aircraft_id: f.aircraft_id,
        data_source_id: f.data_source_id || undefined, required_coverage_pct: f.required_coverage_pct, reviewer_id: f.reviewer_id,
        constraints: { max_flight_minutes: f.max_flight_minutes, battery_reserve_pct: f.battery_reserve_pct, max_wind_mps: f.max_wind_mps,
          altitude_m: f.altitude_m, sidelap_pct: f.sidelap_pct, no_precipitation: f.no_precipitation },
      });
      toast.success(`Draft ${m.id} created — ${m.routes.length} candidate routes simulated`);
      router.push(`/missions/${m.id}`);
    } catch (e) {
      if (e instanceof ApiError) {
        for (const [field, msg] of Object.entries(e.fieldErrors())) {
          const key = field.replace(/^constraints\./, "") as FieldPath<Form>;
          if (key in v) setError(key, { message: msg });
        }
      }
      setServerError(errorMessage(e));
    }
  });

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Module B · Mission wizard" title="New mission plan"
        subtitle="Creates a Draft. The planning simulator then compares candidate routes; a different authorised user must approve before any simulated execution." />
      <ol className="flex flex-wrap gap-2" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s.title}>
            <button type="button" onClick={() => i < step && setStep(i)}
              className={cn("flex items-center gap-2 rounded-full border px-3 py-1 text-[12px]",
                i === step ? "border-accent bg-accent/15 text-ink" : i < step ? "border-ok/40 text-ok" : "border-line-2 text-faint")}>
              <span className="grid size-5 place-items-center rounded-full bg-panel-3 text-[11px]">{i < step ? <Check className="size-3" /> : i + 1}</span>
              {s.title}
            </button>
          </li>
        ))}
      </ol>

      <form onSubmit={(e) => { e.preventDefault(); if (step === STEPS.length - 1) submit(); else next(); }} noValidate>
        <div className="grid gap-4 xl:grid-cols-[1fr_420px]">
          <Card title={`${step + 1}. ${STEPS[step].title}`}>
            {step === 0 && (
              <div className="space-y-3">
                <Field label="Mission name" required error={errors.name?.message} htmlFor="name"><Input id="name" {...register("name")} placeholder="e.g. Seawall follow-up inspection" /></Field>
                <Field label="Description" error={errors.description?.message}><Textarea {...register("description")} /></Field>
                <Field label="Objective type" required error={errors.objective_type?.message}>
                  <Select {...register("objective_type")}>{Object.entries(OBJECTIVES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
                </Field>
                <Field label="Authorised mission objective" required error={errors.objective?.message} htmlFor="objective"
                  hint="Supported: inspection, environmental monitoring, emergency-response support, protective monitoring of your own facilities.">
                  <Textarea id="objective" {...register("objective")} placeholder="What must be observed, and why?" />
                </Field>
              </div>
            )}
            {step === 1 && (
              <div className="space-y-3">
                <Field label="Area of interest" required error={errors.area_id?.message} htmlFor="area_id">
                  <Select id="area_id" {...register("area_id")}><option value="">Select a monitored area…</option>
                    {monitored.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select>
                </Field>
                {area && <p className="text-[12.5px] text-muted">{area.description} Sectors: {area.sectors.map((s) => s.name).join(", ")}.</p>}
                <Field label="Planned date & time (local)" required error={errors.planned_start?.message} htmlFor="planned_start">
                  <Input id="planned_start" type="datetime-local" {...register("planned_start")} />
                </Field>
                {cfg.data && (
                  <OpsMap config={cfg.data} data={feats.data} height={300}
                    layers={{ ...DEFAULT_LAYERS, observations: false, events: false, drones: false, sources: false, weather: false, missionRoutes: false, sectors: true }}
                    focusPolygon={area?.boundary.coordinates[0]} />
                )}
              </div>
            )}
            {step === 2 && (
              <div className="space-y-3">
                <Field label="Aircraft specification profile" required error={errors.aircraft_id?.message} htmlFor="aircraft_id">
                  <Select id="aircraft_id" {...register("aircraft_id")}><option value="">Select…</option>
                    {aircraft.data?.map((a) => <option key={a.id} value={a.id}>{a.callsign} — {a.name}</option>)}</Select>
                </Field>
                {ac && <KV items={[["Endurance", `${ac.max_flight_time_min} min`], ["Battery capacity", `${ac.battery_capacity_wh} Wh`],
                  ["Cruise", `${ac.cruise_speed_mps} m/s at ${ac.cruise_power_w} W`], ["Max wind", `${ac.max_wind_mps} m/s`],
                  ["Camera HFOV", `${ac.camera_hfov_deg}°`], ["Profile", ac.is_synthetic ? "Synthetic sample data" : "Operator-provided"]]} />}
                <Field label="Data source (simulated or connected)" hint="Defaults to the aircraft's telemetry source.">
                  <Select {...register("data_source_id")}><option value="">Aircraft telemetry source (default)</option>
                    {sources.data?.filter((s) => s.source_type === "drone_telemetry").map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>
                </Field>
              </div>
            )}
            {step === 3 && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Max flight duration (min)" required error={errors.max_flight_minutes?.message}
                  hint={ac ? `Aircraft endurance ${ac.max_flight_time_min} min` : undefined}><Input type="number" {...register("max_flight_minutes")} /></Field>
                <Field label="Battery reserve required (%)" required error={errors.battery_reserve_pct?.message}
                  hint={ac ? `Capacity ${ac.battery_capacity_wh} Wh (profile)` : undefined}><Input type="number" {...register("battery_reserve_pct")} /></Field>
                <Field label="Max wind (m/s)" required error={errors.max_wind_mps?.message} hint={ac ? `Aircraft limit ${ac.max_wind_mps} m/s` : undefined}>
                  <Input type="number" step="0.5" {...register("max_wind_mps")} /></Field>
                <Field label="Altitude AGL (m)" required error={errors.altitude_m?.message}><Input type="number" {...register("altitude_m")} /></Field>
                <Field label="Image sidelap (%)" error={errors.sidelap_pct?.message}><Input type="number" {...register("sidelap_pct")} /></Field>
                <Field label="Required observation coverage (%)" required error={errors.required_coverage_pct?.message}><Input type="number" {...register("required_coverage_pct")} /></Field>
                <label className="flex items-center gap-2 text-[13px] sm:col-span-2"><input type="checkbox" className="accent-[#22d3ee]" {...register("no_precipitation")} /> Do not fly in precipitation</label>
                <div className="space-y-2 sm:col-span-2">
                  <Notice tone="info">Weather input: {wx ? `${wx.name} — ${wx.health.status}, last update ${ago(wx.last_success_at)}` : "no weather source configured (estimates will assume calm air)"}.</Notice>
                  <Notice tone="bad">Operational restrictions configured: {restricted.map((r) => r.name).join("; ") || "none"}. Lanes are clipped out of these zones; transits detour around them.</Notice>
                </div>
              </div>
            )}
            {step === 4 && (
              <div className="space-y-3">
                <Field label="Human reviewer (approver)" required error={errors.reviewer_id?.message} htmlFor="reviewer_id"
                  hint="Must be a different user with approval permission (separation of duties).">
                  <Select id="reviewer_id" {...register("reviewer_id")}><option value="">Select reviewer…</option>
                    {reviewers.map((r) => <option key={r.id} value={r.id}>{r.full_name} — {r.role}</option>)}</Select>
                </Field>
                <KV items={[["Name", v.name], ["Objective", `${OBJECTIVES[v.objective_type]} — ${v.objective}`], ["Area", area?.name ?? "—"],
                  ["Planned start", v.planned_start ? new Date(v.planned_start).toUTCString() : "—"], ["Aircraft", ac ? `${ac.callsign} — ${ac.name}` : "—"],
                  ["Constraints", `≤${v.max_flight_minutes} min · reserve ${v.battery_reserve_pct}% · wind ≤${v.max_wind_mps} m/s · ${v.altitude_m} m AGL · sidelap ${v.sidelap_pct}% · ${v.no_precipitation ? "no rain" : "rain allowed"}`],
                  ["Required coverage", `${v.required_coverage_pct}%`], ["Approval status", "Will be created as Draft (not approved)"]]} />
                <Notice tone="sim">Creating the draft runs the deterministic planning simulator. Results are estimates with stated assumptions — not certified flight plans.</Notice>
                {serverError && <p role="alert" className="text-sm text-bad">{serverError}</p>}
              </div>
            )}
            <div className="mt-5 flex justify-between border-t border-line pt-3">
              <Button type="button" variant="ghost" disabled={step === 0} onClick={() => setStep((s) => s - 1)}><ChevronLeft className="size-4" /> Back</Button>
              {step < STEPS.length - 1
                ? <Button type="submit" variant="primary">Next <ChevronRight className="size-4" /></Button>
                : <Button type="submit" variant="primary" loading={form.formState.isSubmitting}>Create draft & simulate routes</Button>}
            </div>
          </Card>
          <Card title="Why these steps?" bodyClassName="space-y-2 text-[12.5px] text-muted">
            <p>Each field maps to a planner input or a governance control:</p>
            <ul className="ml-4 list-disc space-y-1">
              <li><b className="text-ink">Objective</b> is validated against supported uses and recorded in the audit log.</li>
              <li><b className="text-ink">Area</b> sets the polygon; configured restricted zones are subtracted automatically.</li>
              <li><b className="text-ink">Aircraft profile</b> supplies speed, power, battery and camera field of view.</li>
              <li><b className="text-ink">Constraints</b> become hard checks (reserve, duration, wind, rain) and the coverage target.</li>
              <li><b className="text-ink">Reviewer</b> enforces separation of duties: authors can’t approve their own plans.</li>
            </ul>
          </Card>
        </div>
      </form>
    </div>
  );
}
