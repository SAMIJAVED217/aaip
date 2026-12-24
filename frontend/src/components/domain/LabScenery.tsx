import { memo } from "react";
import type { Scene } from "@/components/domain/LabScene";
import { type Lot, type Scenery, sceneryOf, type Spot, type Strip } from "@/lib/scenery";

const rect = (x: number, y: number, w: number, h: number) => `M${x - w / 2},${y - h / 2}h${w}v${h}h${-w}Z`;
const disc = (x: number, y: number, r: number) => `M${x - r},${y}a${r},${r} 0 1,0 ${2 * r},0a${r},${r} 0 1,0 ${-2 * r},0Z`;
/** A bar on a street: `long` in the direction of travel, `wide` across it. */
const bar = (s: Strip, long: number, wide: number, shift = 0) => rect(s.x + (s.along ? 0 : shift), s.y + (s.along ? shift : 0), s.along ? long : wide, s.along ? wide : long);

const ROOF: Record<Lot["kind"], string[]> = {
  house: ["#7a4a34", "#a63f32"], tower: ["#8b929a"], shop: ["#6d747c"], warehouse: ["#6f7f8d"], tanks: ["#59636d"], control: ["#aeb8c0"], substation: ["#4a545e"],
};

/** One building from above. */
function Roof({ q }: { q: Lot }) {
  const [w, h] = [q.w * 0.8, q.h * 0.72], [x, y] = [q.x - w / 2, q.y - h / 2], colors = ROOF[q.kind], thin = Math.min(w, h) * 0.05;
  const line = { stroke: "#0a1626", strokeWidth: thin, fill: "none", opacity: 0.55 };
  return (
    <g>
      <rect x={x} y={y} width={w} height={h} fill={colors[q.tint % colors.length]} stroke="#0a1626" strokeWidth={thin} />
      {q.kind === "house" && <path d={`M${x},${q.y}h${w}`} {...line} />}
      {q.kind === "tower" && <rect x={q.x} y={q.y - h * 0.15} width={w * 0.3} height={h * 0.3} fill="#5f676f" />}
      {q.kind === "shop" && <rect x={x + w * 0.05} y={y} width={w * 0.9} height={h * 0.2} fill={["#c2453a", "#2b7a8c", "#c98a1b"][q.tint % 3]} />}
      {q.kind === "warehouse" && <path d={[0.2, 0.4, 0.6, 0.8].map((u) => `M${x + w * u},${y}v${h}`).join("")} {...line} />}
      {q.kind === "tanks" && <path d={[[-1, -1], [1, -1], [-1, 1], [1, 1]].map(([a, b]) => disc(q.x + a * w * 0.26, q.y + b * h * 0.26, Math.min(w, h) * 0.2)).join("")} fill="#e6eaee" />}
      {q.kind === "control" && <path d={disc(q.x - w * 0.2, q.y + h * 0.1, Math.min(w, h) * 0.24)} fill="#7cc4e4" />}
      {q.kind === "substation" && <path d={rect(q.x - w * 0.25, q.y, w * 0.3, h * 0.6) + rect(q.x + w * 0.25, q.y, w * 0.3, h * 0.6)} fill="#9aa6b1" />}
    </g>
  );
}

function Streets({ s, c }: { s: Scenery; c: number }) {
  const bars = s.zebras.flatMap((z) => { const n = Math.round((z.width / c) * 4); return Array.from({ length: n }, (_, i) => bar(z, c * 0.34, c * 0.12, ((i + 0.5) / n - 0.5) * z.width)); });
  return (
    <>
      <path d={s.kerbs.map((k) => bar(k, c * 1.12, c * 0.12)).join("")} fill="#8f99a3" />
      <path d={s.dashes.map((k) => bar(k, c * 0.5, c * 0.07)).join("")} fill="#f5cf2f" />
      <path d={bars.join("")} fill="#dfe5ea" />
      <path d={s.bays.map((k) => bar(k, c * 0.84, c * 0.04, c * 0.42) + bar(k, c * 0.84, c * 0.04, -c * 0.42)).join("")} fill="#dfe5ea" />
      <path d={s.lamps.map(([x, y]) => disc(x, y, c * 0.07)).join("")} fill="#ffe39a" />
      {s.lights.map(([x, y], i) => (
        <g key={i}>
          <path d={rect(x, y, c * 0.15, c * 0.34)} fill="#0b0f14" />
          {["#3ddc84", "#ffc53d", "#ff4d4d"].map((f, k) => <circle key={f} cx={x} cy={y + (k - 1) * c * 0.1} r={c * 0.04} fill={f} />)}
        </g>
      ))}
    </>
  );
}

/** The fixed part of the flat map: the same roads, buildings and decoration as in the 3D view. It never changes during playback. */
export const LabScenery = memo(function LabScenery({ scene, roads }: { scene: Scene; roads: string }) {
  const s = sceneryOf(scene), c = scene.cell_m, { width: w, height: h } = scene;
  const at = (spots: Spot[], f: (x: number, y: number) => string) => spots.map(([x, y]) => f(x, y)).join("");
  const cars = scene.roads.length > 0, site = s.panels.length > 0;
  return (
    <g data-testid="lab-scenery">
      <rect width={w} height={h} fill={cars ? "#1c3a27" : site ? "#3a4030" : "#0a1626"} />
      {s.sea !== null && <><rect y={s.sea} width={w} height={h - s.sea} fill="#1f4e79" /><rect y={s.sea - 0.4 * c} width={w} height={0.4 * c} fill="#a9b0b6" /></>}
      {s.rivers.map((r) => <g key={r.x0}><rect x={r.x0 - 0.25 * c} width={r.x1 - r.x0 + 0.5 * c} height={h} fill="#6e6546" /><rect x={r.x0} width={r.x1 - r.x0} height={h} fill="#1f4e79" /></g>)}
      <path d={at(s.ponds, (x, y) => disc(x, y, 0.85 * c))} fill="#1f4e79" />
      {s.tracks.map((r, i) => <path key={i} d={rect(r.x, r.y, r.w, r.h)} fill="#6d6350" />)}
      <path d={at(s.panels, (x, y) => rect(x, y - 0.24 * c, 0.92 * c, 0.32 * c) + rect(x, y + 0.26 * c, 0.92 * c, 0.32 * c))} fill="#1d3f77" stroke="#5b83bd" strokeWidth={0.03 * c} />
      <path d={at(s.trees, (x, y) => disc(x, y, (cars ? 0.24 : 0.3) * c))} fill="#2f7d3b" stroke="#1f5a2a" strokeWidth={0.05 * c} />
      {s.fences.map((r, i) => <polyline key={i} points={r.map((q) => q.join(",")).join(" ")} fill="none" stroke="#aeb8c2" strokeWidth={0.12 * c} strokeDasharray={`${0.5 * c} ${0.15 * c}`} />)}
      <path d={at(s.pads, (x, y) => disc(x, y, 0.62 * c))} fill="#39424b" stroke="#f5cf2f" strokeWidth={0.08 * c} />
      <path d={roads} fill="#343b45" fillRule="evenodd" />
      {cars && <Streets s={s} c={c} />}
      {scene.obstacles.filter((o) => !o.air_only && o.top_m !== null && s.lots.length > 0).map((o) => <path key={o.name} d={o.rings.map((p) => p.map((r) => `M${r.map((q) => q.join(",")).join("L")}Z`).join("")).join("")} fill={cars && scene.mission !== "observe" ? "#3f6b3a" : "#5a5f58"} />)}
      {s.lots.map((q, i) => <Roof key={i} q={q} />)}
    </g>
  );
});
