"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PenSquare, SplitSquareHorizontal } from "lucide-react";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";
import { toast } from "sonner";
import {
  Badge, Button, Card, ErrorState, Field, Id, Input, KV, Loading, Modal, Notice, PageHeader, Select, SimBadge, StatusBadge, Textarea,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, fmtTime, titleCase } from "@/lib/format";
import type { Asset, Comparison, Finding } from "@/lib/types";

type Detail = Comparison & { before: Asset; after: Asset; heatmap: Asset | null; overlay: Asset | null; findings: Finding[]; categories: Record<string, string> };

const ORIGIN_TONE = { computed: "accent", analyst_annotation: "ok", illustrative_sample: "sim" } as const;
const ORIGIN_LABEL = { computed: "Computed (OpenCV)", analyst_annotation: "Analyst annotation", illustrative_sample: "Illustrative sample" } as const;

export default function ComparisonPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["comparison", id], queryFn: () => api.get<Detail>(`/comparisons/${id}`) });
  const [mode, setMode] = useState<"slider" | "side" | "heatmap">("slider");
  const [pos, setPos] = useState(50);
  const [sel, setSel] = useState<string | null>(null);
  const [draw, setDraw] = useState(false);
  const [box, setBox] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  const c = q.data;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!c) return <Loading />;
  const finding = c.findings.find((f) => f.id === sel);

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`Module C · Change detection · ${c.id}`} title={c.title}
        subtitle={<>{c.method} · {c.stats.changed_pixel_pct}% of pixels changed · {c.stats.region_count} computed region(s) · before {fmtTime(c.before.captured_at)} → after {fmtTime(c.after.captured_at)}</>}
        actions={<>{(c.before.is_synthetic || c.after.is_synthetic) && <SimBadge />}</>} />
      <div className="grid gap-4 xl:grid-cols-[1.5fr_1fr]">
        <Card bodyClassName="p-2" title="Imagery viewer" actions={<>
          {(["slider", "side", "heatmap"] as const).map((m) => (
            <Button key={m} size="sm" variant={mode === m ? "primary" : "ghost"} onClick={() => setMode(m)}>
              {m === "slider" ? <><SplitSquareHorizontal className="size-3.5" /> Slider</> : m === "side" ? "Side by side" : "Difference heatmap"}
            </Button>))}
          {can("observation:review") && <Button size="sm" variant={draw ? "primary" : "outline"} onClick={() => setDraw(!draw)} title="Drag on the image to mark a region of interest"><PenSquare className="size-3.5" /> {draw ? "Drawing…" : "Annotate"}</Button>}
        </>}>
          {mode === "side" ? (
            <div className="grid grid-cols-2 gap-2">
              <ImgLabel label={`Before · ${fmtTime(c.before.captured_at)}`}><img src={c.before.url} alt="before" className="mx-auto w-full" style={{ maxWidth: `min(100%, calc(70vh * ${(c.after.width ?? 1) / (c.after.height ?? 1)}))` }} /></ImgLabel>
              <ImgLabel label={`After · ${fmtTime(c.after.captured_at)}`}><ImageWithBoxes c={c} src={c.after.url} sel={sel} onSel={setSel} draw={draw} onDraw={(b) => { setBox(b); setDraw(false); }} /></ImgLabel>
            </div>
          ) : mode === "heatmap" ? (
            <ImgLabel label="Lab-space difference after normalisation (brighter = larger difference)">
              <ImageWithBoxes c={c} src={c.heatmap?.url ?? c.after.url} sel={sel} onSel={setSel} draw={false} onDraw={() => {}} />
            </ImgLabel>
          ) : (
            <div>
              <div className="relative select-none overflow-hidden rounded" data-testid="compare-slider">
                <ImageWithBoxes c={c} src={c.after.url} beforeSrc={draw ? undefined : c.before.url} pos={pos} sel={sel} onSel={setSel} draw={draw}
                  onDraw={(b) => { setBox(b); setDraw(false); }} />
                <span className="pointer-events-none absolute left-2 top-2 rounded bg-black/60 px-1.5 text-[11px]">BEFORE {fmtTime(c.before.captured_at)}</span>
                <span className="pointer-events-none absolute right-2 top-2 rounded bg-black/60 px-1.5 text-[11px]">AFTER {fmtTime(c.after.captured_at)}</span>
              </div>
              <input type="range" min={0} max={100} value={pos} onChange={(e) => setPos(Number(e.target.value))} aria-label="Before/after slider" className="mt-2 w-full accent-[#22d3ee]" />
            </div>
          )}
          <p className="px-1 pt-1 text-[11.5px] text-muted">Boxes: <span className="text-accent">cyan = computed</span> · <span className="text-ok">green = analyst annotation</span> · <span className="text-sim">pink = illustrative sample</span>. Click a box to review it.</p>
        </Card>

        <div className="space-y-4">
          {finding ? <FindingReview f={finding} categories={c.categories} onClose={() => setSel(null)} /> : (
            <Card title={`Findings (${c.findings.length})`} bodyClassName="p-0">
              <ul className="divide-y divide-line">
                {c.findings.map((f) => (
                  <li key={f.id}>
                    <button onClick={() => setSel(f.id)} className="w-full px-3.5 py-2.5 text-left hover:bg-panel-2">
                      <div className="flex items-center gap-1.5"><Badge tone={ORIGIN_TONE[f.origin]}>{ORIGIN_LABEL[f.origin]}</Badge><StatusBadge status={f.status} /></div>
                      <div className="mt-1 text-[13px] font-medium">{f.title}</div>
                      <div className="text-[11.5px] text-muted">
                        {f.category_label}{f.machine_category && f.machine_category !== f.category && <> (machine said: {titleCase(f.machine_category)})</>}
                        {f.change_magnitude !== null && <> · magnitude {f.change_magnitude}</>}{f.area_m2 && <> · {f.area_m2} m²</>}
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card title="Method, alignment & limitations">
            <KV className="text-[12px]" items={[
              ["Method", c.method], ["Parameters", Object.entries(c.params).map(([k, v]) => `${k}=${String(v)}`).join(", ")],
              ["Alignment", c.stats.alignment.applied ? `shift ${c.stats.alignment.dx_px}/${c.stats.alignment.dy_px} px corrected (ECC r=${c.stats.alignment.ecc_correlation})` : `not applied — ${c.stats.alignment.reason}`],
              ["Lightness shift", `${c.stats.normalisation?.L?.mean_shift ?? "—"} (normalised)`],
              ["Confidence", "Not provided — pixel differencing has no calibrated confidence; magnitude ≠ probability"],
            ]} />
            <ul className="ml-4 mt-2 list-disc space-y-0.5 text-[12px] text-muted">{c.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
          </Card>
        </div>
      </div>
      {box && <AnnotationDialog cmpId={c.id} box={box} categories={c.categories} onClose={() => setBox(null)} />}
    </div>
  );
}

function ImgLabel({ label, children }: { label: string; children: React.ReactNode }) {
  return <figure className="space-y-1">{children}<figcaption className="text-[11px] text-muted">{label}</figcaption></figure>;
}

function ImageWithBoxes({ c, src, sel, onSel, draw, onDraw, beforeSrc, pos = 50 }: {
  c: Detail; src: string; sel: string | null; onSel: (id: string) => void; draw: boolean; onDraw: (b: { x: number; y: number; w: number; h: number }) => void;
  beforeSrc?: string; pos?: number;
}) {
  const W = c.after.width ?? 1, H = c.after.height ?? 1;
  const ref = useRef<HTMLDivElement>(null);
  const [start, setStart] = useState<{ x: number; y: number } | null>(null);
  const [cur, setCur] = useState<{ x: number; y: number } | null>(null);
  const toPx = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    return { x: Math.round(((e.clientX - r.left) / r.width) * W), y: Math.round(((e.clientY - r.top) / r.height) * H) };
  };
  const rect = start && cur ? { x: Math.min(start.x, cur.x), y: Math.min(start.y, cur.y), w: Math.abs(cur.x - start.x), h: Math.abs(cur.y - start.y) } : null;
  return (
    <div ref={ref} className={cn("relative mx-auto", draw && "cursor-crosshair")} style={{ maxWidth: `min(100%, calc(70vh * ${W / H}))` }}
      onMouseDown={(e) => { if (draw) { setStart(toPx(e)); setCur(toPx(e)); } }}
      onMouseMove={(e) => { if (draw && start) setCur(toPx(e)); }}
      onMouseUp={() => { if (draw && rect && rect.w > 4 && rect.h > 4) onDraw(rect); setStart(null); setCur(null); }}>
      <img src={src} alt="after" className="w-full" draggable={false} />
      {beforeSrc && (
        <>
          <div className="pointer-events-none absolute inset-0" style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}>
            <img src={beforeSrc} alt="before" className="w-full" draggable={false} />
          </div>
          <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-accent shadow-[0_0_8px_#22d3ee]" style={{ left: `${pos}%` }} />
        </>
      )}
      <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 size-full" preserveAspectRatio="none">
        {c.findings.filter((f) => f.bbox).map((f) => {
          const b = f.bbox!;
          const color = f.origin === "computed" ? "#22d3ee" : f.origin === "analyst_annotation" ? "#34d399" : "#f472b6";
          return (
            <g key={f.id} className={draw ? "pointer-events-none" : "cursor-pointer"} onClick={(e) => { e.stopPropagation(); onSel(f.id); }}>
              <rect x={b.x} y={b.y} width={b.w} height={b.h} fill={sel === f.id ? `${color}33` : "transparent"} stroke={color}
                strokeWidth={sel === f.id ? 4 : 2} strokeDasharray={f.origin === "computed" ? undefined : "8 5"} vectorEffect="non-scaling-stroke" />
              {f.status === "rejected" && <line x1={b.x} y1={b.y} x2={b.x + b.w} y2={b.y + b.h} stroke={color} strokeWidth={2} vectorEffect="non-scaling-stroke" />}
            </g>
          );
        })}
        {rect && <rect x={rect.x} y={rect.y} width={rect.w} height={rect.h} fill="#34d39922" stroke="#34d399" strokeWidth={2} vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
  );
}

function FindingReview({ f, categories, onClose }: { f: Finding; categories: Record<string, string>; onClose: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [decision, setDecision] = useState<"accept" | "reject" | "needs_more_evidence" | "recategorize" | "annotate">("accept");
  const [category, setCategory] = useState(f.category);
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const [createObs, setCreateObs] = useState(true);
  const m = useMutation({
    mutationFn: () => api.post<Finding & { created_observation_id: string | null }>(`/findings/${f.id}/review`, {
      decision, reason, category: decision === "recategorize" ? category : undefined,
      linked_evidence: evidence.split(/[\s,]+/).filter(Boolean), create_observation: decision === "accept" && createObs,
    }),
    onSuccess: (r) => {
      toast.success(`Finding ${f.id}: ${r.status}${r.created_observation_id ? ` · observation ${r.created_observation_id} created` : ""}`);
      setReason("");
      qc.invalidateQueries({ queryKey: ["comparison"] });
      qc.invalidateQueries({ queryKey: ["findings"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const needReason = decision !== "needs_more_evidence" && decision !== "annotate";
  return (
    <Card title={f.title} subtitle={<><Id>{f.id}</Id> · {ORIGIN_LABEL[f.origin]}</>} actions={<Button size="sm" variant="ghost" onClick={onClose}>Back to list</Button>}>
      <div className="space-y-3">
        <div className="flex flex-wrap gap-1"><StatusBadge status={f.status} /><Badge tone={ORIGIN_TONE[f.origin]}>{ORIGIN_LABEL[f.origin]}</Badge></div>
        {f.origin === "illustrative_sample" && <Notice tone="sim">Illustrative sample — hand-placed for demonstration, not derived from data.</Notice>}
        <KV className="text-[12px]" items={[
          ["Current category", f.category_label], ["Machine category", f.machine_category ? titleCase(f.machine_category) : "n/a (not computed)"],
          ["Change magnitude", f.change_magnitude !== null ? `${f.change_magnitude} (normalised pixel difference, not a probability)` : "—"],
          ["Confidence", f.confidence !== null ? String(f.confidence) : "Not provided by method"],
          ["Area", f.area_m2 ? `${f.area_m2} m²` : "—"], ["Location", f.location ? `${f.location.lat.toFixed(5)}, ${f.location.lon.toFixed(5)}` : "—"],
          ["Linked observation", f.observation_id ? <Id key="o" href={`/observations/${f.observation_id}`}>{f.observation_id}</Id> : "—"],
        ]} />
        <ul className="ml-4 list-disc space-y-0.5 text-[12px] text-muted">{f.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
        <details className="text-[12px]"><summary className="cursor-pointer text-muted">Original machine result (immutable)</summary>
          <pre className="mono mt-1 max-h-40 overflow-auto rounded bg-panel-2 p-2 text-[10.5px] text-muted">{JSON.stringify(f.original_result, null, 2)}</pre></details>
        {f.reviews && f.reviews.length > 0 && (
          <div className="text-[12px]"><div className="mb-1 font-semibold text-muted">Review history</div>
            <ul className="space-y-1">{f.reviews.map((r, i) => (
              <li key={i} className="rounded bg-panel-2 px-2 py-1"><b>{r.decision}</b> by {r.reviewer} · {fmtTime(r.at)}{r.from_category && <> · {titleCase(r.from_category)} → {titleCase(r.to_category ?? "")}</>}<div className="text-muted">{r.reason}</div></li>
            ))}</ul></div>
        )}
        {can("observation:review") && (
          <div className="space-y-2 border-t border-line pt-3">
            <div className="text-[12px] font-semibold">Analyst verification</div>
            <div className="flex flex-wrap gap-1">
              {(["accept", "reject", "needs_more_evidence", "recategorize", "annotate"] as const).map((d) => (
                <Button key={d} size="sm" variant={decision === d ? "primary" : "outline"} onClick={() => setDecision(d)}>{titleCase(d)}</Button>))}
            </div>
            {decision === "recategorize" && (
              <Field label="Corrected category"><Select value={category} onChange={(e) => setCategory(e.target.value)}>
                {Object.entries(categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>)}
            <Field label={needReason ? "Reason for decision (required)" : "Note"}><Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What evidence supports this decision?" /></Field>
            <Field label="Link supporting evidence (IDs, optional)" hint="Observation or image IDs, e.g. OBS-1039 IMG-COAST-T20"><Input value={evidence} onChange={(e) => setEvidence(e.target.value)} /></Field>
            {decision === "accept" && !f.observation_id && f.location && (
              <label className="flex items-center gap-1.5 text-[12px] text-muted"><input type="checkbox" className="accent-[#22d3ee]" checked={createObs} onChange={(e) => setCreateObs(e.target.checked)} /> Create a verified observation from this finding</label>)}
            <Button variant="primary" size="sm" loading={m.isPending} disabled={needReason && reason.trim().length < 5} onClick={() => m.mutate()}>Record decision</Button>
          </div>
        )}
      </div>
    </Card>
  );
}

function AnnotationDialog({ cmpId, box, categories, onClose }: { cmpId: string; box: { x: number; y: number; w: number; h: number }; categories: Record<string, string>; onClose: () => void }) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("Analyst region of interest");
  const [category, setCategory] = useState("other");
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => api.post(`/comparisons/${cmpId}/annotations`, { bbox: box, category, title, note }),
    onSuccess: () => { toast.success("Annotation added (marked as analyst-drawn, not computed)"); qc.invalidateQueries({ queryKey: ["comparison", cmpId] }); onClose(); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="New analyst annotation" description={`Region x=${box.x} y=${box.y} ${box.w}×${box.h} px`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={m.isPending} onClick={() => m.mutate()}>Save annotation</Button></>}>
      <div className="space-y-3">
        <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
        <Field label="Category"><Select value={category} onChange={(e) => setCategory(e.target.value)}>{Object.entries(categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Note"><Textarea value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </div>
    </Modal>
  );
}
