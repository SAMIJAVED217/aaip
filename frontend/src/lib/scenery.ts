// What a test problem looks like, worked out once for the 3D view and the flat map, so that both show the same place.
// Roads, buildings, closed areas, lanes and posts come from the problem and the plan. Everything else here is decoration:
// it stands beside the roads and below the flight levels, and the planners know nothing about it.

import type { LabResult, Scene } from "@/components/domain/LabScene";

export type Spot = [number, number];
type Ring = Spot[];
export type LotKind = "house" | "tower" | "shop" | "warehouse" | "tanks" | "control" | "substation";
export type Lot = { x: number; y: number; w: number; h: number; top: number; kind: LotKind; tint: number };
export type Strip = { x: number; y: number; along: boolean; width: number }; // along: the street runs in the x direction
export type Scenery = {
  kerbs: Strip[]; dashes: Strip[]; zebras: Strip[]; bays: Strip[]; lights: Spot[]; lamps: Spot[];
  trees: Spot[]; ponds: Spot[]; rivers: { x0: number; x1: number }[]; lots: Lot[];
  panels: Spot[]; tracks: { x: number; y: number; w: number; h: number }[]; pads: Spot[]; fences: Ring[]; sea: number | null;
};

const inRing = (x: number, y: number, ring: Ring) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [a, b] = [ring[i], ring[j]];
    if (a[1] > y !== b[1] > y && x < ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
};
/** The first ring of a polygon is its outline, the others are holes. */
export const inside = (x: number, y: number, polys: Ring[][]) => polys.some((p) => p.reduce((n, r) => n + (inRing(x, y, r) ? 1 : 0), 0) % 2 === 1);

const box = (r: Ring) => { const xs = r.map((q) => q[0]), ys = r.map((q) => q[1]); return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]; };

const KINDS: Record<string, LotKind[]> = {
  observe: ["warehouse", "tanks", "control", "substation"],
  site: ["warehouse", "control", "tanks"],
  town: ["tower", "house", "shop", "house"],
};

/** Splits a rectangular obstacle into building lots; null for any other shape. */
export function lotsOf(o: Scene["obstacles"][number], i: number, p: Scene): Lot[] | null {
  if (o.top_m === null || o.air_only) return null;
  const ring = o.rings[0][0], [x0, y0, x1, y1] = box(ring);
  if (o.rings.length > 1 || !ring.every(([x, y]) => (x === x0 || x === x1) && (y === y0 || y === y1))) return null;
  const kinds = KINDS[p.mission ?? ""] ?? KINDS.town;
  const lot = Math.max(2 * p.cell_m, Math.max(x1 - x0, y1 - y0) / 3), nx = Math.max(1, Math.round((x1 - x0) / lot)), ny = Math.max(1, Math.round((y1 - y0) / lot));
  const out: Lot[] = [];
  for (let a = 0; a < nx; a++) for (let b = 0; b < ny; b++) {
    const n = i * 3 + a + b * 2;
    out.push({ x: x0 + ((a + 0.5) * (x1 - x0)) / nx, y: y0 + ((b + 0.5) * (y1 - y0)) / ny, w: (x1 - x0) / nx, h: (y1 - y0) / ny, top: o.top_m, kind: kinds[n % kinds.length], tint: n });
  }
  return out;
}

export function sceneryOf(p: Scene): Scenery {
  const out: Scenery = { kerbs: [], dashes: [], zebras: [], bays: [], lights: [], lamps: [], trees: [], ponds: [], rivers: [], lots: [], panels: [], tracks: [], pads: [], fences: [], sea: null };
  if (p.zones) return out; // the delivery city is drawn from its own data
  p.obstacles.forEach((o, i) => out.lots.push(...(lotsOf(o, i, p) ?? [])));
  if (p.roads.length) town(p, out);
  else if (p.mission === "site") site(p, out);
  return out;
}

const SIDES = [[1, 0], [-1, 0], [0, 1], [0, -1]];

function town(p: Scene, out: Scenery) {
  const c = p.cell_m, n = Math.round(p.width / c), m = Math.round(p.height / c);
  const mid = (i: number) => (i + 0.5) * c;
  const cells = Array.from({ length: n * m }, (_, q) => inside(mid(q % n), mid(Math.floor(q / n)), p.roads));
  const road = (i: number, j: number) => i >= 0 && j >= 0 && i < n && j < m && cells[j * n + i];
  const around = (i: number, j: number) => SIDES.filter(([a, b]) => road(i + a, j + b));
  const blocks = p.obstacles.filter((o) => !o.air_only).flatMap((o) => o.rings);

  // dead ends are parking bays, everything else is street
  const bay = new Set<number>();
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) if (road(i, j)) {
    const next = around(i, j);
    if (next.length === 1) { bay.add(j * n + i); out.bays.push({ x: mid(i), y: mid(j), along: next[0][0] !== 0, width: c }); }
    for (const [a, b] of SIDES) if (!road(i + a, j + b)) out.kerbs.push({ x: mid(i) + (a * c) / 2, y: mid(j) + (b * c) / 2, along: b !== 0, width: c });
  }
  const street = (i: number, j: number) => road(i, j) && !bay.has(j * n + i);

  // straight pieces of street, one or two cells wide: where along the street, and which cells they take
  const span = (i: number, j: number, a: number, b: number) => { let k = 0; while (street(i + (k + 1) * a, j + (k + 1) * b)) k++; return k; };
  const straight = new Map<string, { i: number; j: number; along: boolean; b: number }>(), used = new Set<number>();
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) for (const along of [true, false]) {
    if (!street(i, j)) continue;
    const [di, dj] = along ? [0, 1] : [1, 0], b = span(i, j, di, dj);
    if (span(i, j, -di, -dj) || b > 1 || (b === 0 && !street(i + dj, j + di) && !street(i - dj, j - di))) continue;
    if (span(i, j, dj, di) + span(i, j, -dj, -di) <= b) continue; // longer across than along: the other direction
    straight.set(`${i},${j},${along}`, { i, j, along, b });
    for (let k = 0; k <= b; k++) used.add((j + k * dj) * n + i + k * di);
  }
  // what is left over are bends and crossroads; count the streets that meet there
  const seen = new Set<number>();
  for (let q = 0; q < n * m; q++) {
    if (seen.has(q) || used.has(q) || !street(q % n, Math.floor(q / n))) continue;
    const part: number[] = [], todo = [q];
    seen.add(q);
    while (todo.length) {
      const v = todo.pop()!, i = v % n, j = Math.floor(v / n);
      part.push(v);
      for (const [a, b] of SIDES) { const w = (j + b) * n + i + a; if (street(i + a, j + b) && !used.has(w) && !seen.has(w)) { seen.add(w); todo.push(w); } }
    }
    const [i0, i1] = [Math.min(...part.map((v) => v % n)), Math.max(...part.map((v) => v % n))], [j0, j1] = [Math.min(...part.map((v) => Math.floor(v / n))), Math.max(...part.map((v) => Math.floor(v / n)))];
    const arms: { key: string; s: number }[] = [];
    for (const [key, r] of straight) for (const s of [1, -1]) {
      const [a, b] = r.along ? [r.i + s, r.j] : [r.i, r.j + s];
      if (part.includes(b * n + a)) arms.push({ key, s });
    }
    if (arms.length < 3) continue;
    for (const { key, s } of arms) {
      const r = straight.get(key)!, [di, dj] = r.along ? [0, 1] : [1, 0], half = (r.b * c) / 2;
      out.zebras.push({ x: mid(r.i) + di * half + dj * s * 0.27 * c, y: mid(r.j) + dj * half + di * s * 0.27 * c, along: r.along, width: (r.b + 1) * c });
      straight.delete(key);
    }
    const e = 0.17 * c; // just off the road, on opposite corners
    for (const [x, y] of [[i0 * c - e, j0 * c - e], [(i1 + 1) * c + e, (j1 + 1) * c + e]] as Spot[]) if (!inside(x, y, p.roads) && x > 0 && y > 0 && x < p.width && y < p.height) out.lights.push([x, y]);
  }
  for (const { i, j, along, b } of straight.values()) {
    const [di, dj] = along ? [0, 1] : [1, 0], half = (b * c) / 2;
    out.dashes.push({ x: mid(i) + di * half, y: mid(j) + dj * half, along, width: (b + 1) * c });
    if ((along ? i : j) % 4 === 1) { const q: Spot = [mid(i) - di * 0.66 * c, mid(j) - dj * 0.66 * c]; if (!inside(q[0], q[1], p.roads)) out.lamps.push(q); }
  }

  // a river where a wide band without any road separates two parts of the town: only flying helps there
  const empty = Array.from({ length: n }, (_, i) => !Array.from({ length: m }, (_, j) => road(i, j)).some(Boolean));
  const first = empty.indexOf(false), last = empty.lastIndexOf(false);
  for (let i = first; i <= last; i++) if (empty[i]) { let e = i; while (empty[e + 1]) e++; if (e - i >= 2 && !blocks.some((r) => { const [x0, , x1] = box(r[0]); return x1 > i * c && x0 < (e + 1) * c; })) out.rivers.push({ x0: (i + 0.55) * c, x1: (e + 0.45) * c }); i = e; }
  const wet = (x: number) => out.rivers.some((r) => x > r.x0 - 0.5 * c && x < r.x1 + 0.5 * c);

  const free: Spot[] = [];
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) if (!road(i, j) && !inside(mid(i), mid(j), blocks) && !wet(mid(i))) free.push([mid(i), mid(j)]);
  const key = (x: number, y: number) => `${Math.round(x / c - 0.5)},${Math.round(y / c - 0.5)}`, open = new Set(free.map(([x, y]) => key(x, y)));
  const clear = ([x, y]: Spot) => [-1, 0, 1].every((a) => [-1, 0, 1].every((b) => open.has(key(x + a * c, y + b * c))));
  for (const q of free) if (out.ponds.length < 3 && clear(q) && out.ponds.every((o) => Math.hypot(o[0] - q[0], o[1] - q[1]) > 4 * c)) out.ponds.push(q);
  out.trees = free.filter(([x, y], i) => (i * 37) % 7 < 2 && out.ponds.every((q) => Math.hypot(q[0] - x, q[1] - y) > 2 * c));
}

/** A solar field behind a sea wall, with service roads between the rows of panels. */
function site(p: Scene, out: Scenery) {
  const c = p.cell_m, n = Math.round(p.width / c), m = Math.round(p.height / c);
  out.sea = (m - 2) * c;
  out.pads = p.drones.map((d) => [d.start[0], d.start[1]]);
  const areas = p.obstacles.map((o) => box(o.rings[0][0]));
  const taken = (x: number, y: number) => areas.some(([x0, y0, x1, y1]) => x > x0 - c && x < x1 + c && y > y0 - c && y < y1 + c);
  const across = [2, Math.round(m / 2)], down: number[] = [];
  for (let i = 1; i < n; i += 9) down.push(i);
  for (const j of across) out.tracks.push({ x: p.width / 2, y: (j + 0.5) * c, w: p.width - 1.2 * c, h: 0.7 * c });
  for (const i of down) out.tracks.push({ x: (i + 0.5) * c, y: ((m - 1) / 2) * c, w: 0.7 * c, h: (m - 5) * c });
  for (let i = 1; i < n - 1; i++) for (let j = 4; j < m - 4; j++) if (!down.includes(i) && !across.includes(j) && !taken((i + 0.5) * c, (j + 0.5) * c)) out.panels.push([(i + 0.5) * c, (j + 0.5) * c]);
  const rect = (x0: number, y0: number, x1: number, y1: number): Ring => [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  out.fences.push(rect(0.3 * c, 0.1 * c, p.width - 0.3 * c, (m - 2.9) * c));
  p.obstacles.forEach((o, i) => {
    if (o.top_m !== null) return;
    const [x0, y0, x1, y1] = areas[i];
    out.fences.push(rect(x0, y0, x1, y1));
    for (const [a, b] of [[0.27, 0.27], [0.73, 0.27], [0.27, 0.73], [0.73, 0.73]]) out.lots.push({ x: x0 + a * (x1 - x0), y: y0 + b * (y1 - y0), w: (x1 - x0) * 0.36, h: (y1 - y0) * 0.36, top: 8, kind: "substation", tint: 0 });
  });
  for (let i = 0; i < n; i += 2) if (!p.drones.some((d) => Math.abs(d.start[0] - (i + 0.5) * c) < 1.6 * c)) out.trees.push([(i + 0.5) * c, 0.9 * c]);
}

export type Pass = { drone: number; from: Spot; to: Spot; start_s: number; end_s: number };

/** When each survey lane is flown, by whom and in which direction. */
export function passes(p: Scene, r: LabResult | null): Pass[] {
  const out: Pass[] = [];
  if (!r) return out;
  const flat = (a: Spot, b: Spot) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  for (const [a, b] of Object.values(p.lanes)) {
    search: for (let i = 0; i < r.drones.length; i++) {
      const path = r.drones[i].path;
      for (let n = 1; n < path.length; n++) {
        const [t0, x0, y0, z0] = path[n - 1], [t1, x1, y1, z1] = path[n], u: Spot = [x0, y0], v: Spot = [x1, y1], long = flat(u, v);
        if (z0 !== z1 || Math.abs(z0 - p.levels_m[0]) > 0.01 || long < flat(a, b) - 0.05) continue;
        if ([a, b].some((q) => flat(u, q) + flat(q, v) - long > 0.01)) continue;
        const when = (q: Spot) => t0 + ((t1 - t0) * flat(u, q)) / long, [s, e] = when(a) < when(b) ? [a, b] : [b, a];
        out.push({ drone: i, from: s, to: e, start_s: when(s), end_s: when(e) });
        break search;
      }
    }
  }
  return out;
}
/** The part of a lane that has been flown at time t, from 0 to 1. */
export const flown = (q: Pass, t: number) => Math.min(1, Math.max(0, (t - q.start_s) / (q.end_s - q.start_s)));
