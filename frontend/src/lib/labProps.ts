// Builds the scenery of `scenery.ts` in 3D. Equal things are drawn together, so a large town stays quick.

import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Lot, Scenery, Strip } from "./scenery";

export const paint = (color: string | number, rough = 0.85, metal = 0) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });

export function mesh(geo: THREE.BufferGeometry, mat: THREE.Material, x = 0, y = 0, z = 0, shadow = true) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z);
  m.castShadow = shadow;
  m.receiveShadow = true;
  return m;
}

/** Paints a shape in one colour, so that many shapes can be joined and drawn together. */
export function part(geo: THREE.BufferGeometry, color: string, move: (g: THREE.BufferGeometry) => void = () => {}) {
  const g = geo.index ? geo.toNonIndexed() : geo;
  move(g);
  const c = new THREE.Color(color), n = g.attributes.position.count, rgb = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) rgb.set([c.r, c.g, c.b], i * 3);
  g.setAttribute("color", new THREE.BufferAttribute(rgb, 3));
  g.deleteAttribute("uv");
  return g;
}

export function windows(wall: string, glass = "#33475c") {
  const c = document.createElement("canvas");
  c.width = 64; c.height = 96;
  const g = c.getContext("2d")!;
  g.fillStyle = wall; g.fillRect(0, 0, 64, 96);
  for (let y = 0; y < 5; y++) for (let x = 0; x < 4; x++) { g.fillStyle = (x * 7 + y * 3) % 5 < 2 ? "#ffe39a" : glass; g.fillRect(6 + x * 14, 8 + y * 18, 9, 11); }
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  return new THREE.MeshStandardMaterial({ map, roughness: 0.8 });
}

const cube = (x: number, y: number, z: number) => new THREE.BoxGeometry(x, y, z);
const rod = (r0: number, r1: number, h: number, k = 10) => new THREE.CylinderGeometry(r0, r1, h, k);
const at = (x: number, y: number, z: number) => (g: THREE.BufferGeometry) => { g.translate(x, y, z); };

/** One building on a lot of w x d, never higher than h. */
export function building(kind: Lot["kind"], tint: number, w: number, d: number, h: number) {
  const g = new THREE.Group();
  if (kind === "tower") {
    const top = paint("#8b929a"), side = windows(["#a7adb4", "#b9a68f", "#93a7bd"][tint % 3]);
    const body = mesh(cube(w * 0.7, h * 0.94, d * 0.7), top, 0, h * 0.47, 0);
    body.material = [side, side, top, top, side, side] as unknown as THREE.MeshStandardMaterial;
    g.add(body, mesh(cube(w * 0.22, h * 0.06, d * 0.2), top, w * 0.12, h * 0.97, 0));
  } else if (kind === "house") {
    const [ww, dd, wall] = [w * 0.78, d * 0.66, h * 0.5], look = tint % 2;
    g.add(mesh(cube(ww, wall, dd), paint(look ? "#efe0c2" : "#c9d3db"), 0, wall / 2, 0));
    const s = new THREE.Shape([new THREE.Vector2(-dd * 0.6, 0), new THREE.Vector2(dd * 0.6, 0), new THREE.Vector2(0, h * 0.42)]);
    const roof = mesh(new THREE.ExtrudeGeometry(s, { depth: ww * 1.1, bevelEnabled: false }), paint(look ? "#a63f32" : "#7a4a34"), -ww * 0.55, wall, 0);
    roof.rotation.y = Math.PI / 2;
    g.add(roof, mesh(cube(ww * 0.16, wall * 0.6, 0.004), paint("#5a3a24"), 0, wall * 0.3, dd / 2));
    for (const x of [-0.3, 0.3]) g.add(mesh(cube(ww * 0.16, wall * 0.3, 0.004), paint("#ffe39a", 0.4), ww * x, wall * 0.55, dd / 2, false));
    g.add(mesh(cube(ww * 0.09, h * 0.25, ww * 0.09), paint("#8a5a48"), ww * 0.28, h * 0.78, 0));
  } else if (kind === "shop") {
    const [ww, dd, wall] = [w * 0.82, d * 0.7, h * 0.55], color = ["#c2453a", "#2b7a8c", "#c98a1b"][tint % 3];
    g.add(mesh(cube(ww, wall, dd), paint("#e8e2d6"), 0, wall / 2, 0), mesh(cube(ww * 1.04, h * 0.05, dd * 1.04), paint("#6d747c"), 0, wall + h * 0.025, 0));
    g.add(mesh(cube(ww * 0.8, wall * 0.42, 0.004), paint("#9fd4ea", 0.2, 0.1), 0, wall * 0.3, dd / 2, false), mesh(cube(ww * 0.7, h * 0.16, 0.006), paint(color), 0, wall * 1.02, dd / 2 + 0.002));
    const awning = mesh(cube(ww * 0.9, 0.004, dd * 0.22), paint(color), 0, wall * 0.62, dd * 0.6);
    awning.rotation.x = 0.35;
    g.add(awning);
  } else if (kind === "warehouse") {
    const [ww, dd, wall] = [w * 0.86, d * 0.8, h * 0.62];
    g.add(mesh(cube(ww, wall, dd), paint(["#9fb0bf", "#b7b09c"][tint % 2], 0.6, 0.2), 0, wall / 2, 0));
    const roof = mesh(new THREE.CylinderGeometry(dd / 2, dd / 2, ww, 18, 1, false, 0, Math.PI), paint("#6f7f8d", 0.5, 0.3), 0, wall, 0);
    roof.rotation.z = Math.PI / 2;
    roof.scale.x = (h * 0.36) / (dd / 2);
    g.add(roof);
    for (const x of [-0.27, 0.27]) g.add(mesh(cube(ww * 0.3, wall * 0.7, 0.004), paint("#47525d"), ww * x, wall * 0.35, dd / 2, false));
  } else if (kind === "tanks") {
    const r = Math.min(w, d) * 0.21;
    for (const [x, z, t] of [[-0.24, -0.2, 0.92], [0.24, -0.2, 0.75], [-0.24, 0.24, 0.75], [0.24, 0.24, 0.92]]) {
      g.add(mesh(rod(r, r, h * t, 22), paint("#e6eaee", 0.45, 0.25), x * w, (h * t) / 2, z * d), mesh(rod(r * 1.02, r * 1.02, h * 0.06, 22), paint("#d9822b"), x * w, h * t * 0.8, z * d, false));
    }
    g.add(mesh(cube(w * 0.5, h * 0.05, d * 0.04), paint("#8b98a6", 0.4, 0.5), 0, h * 0.2, 0));
  } else if (kind === "control") {
    const low = h * 0.38, glass = paint("#7cc4e4", 0.15, 0.3);
    g.add(mesh(cube(w * 0.82, low, d * 0.72), paint("#d5dbe0"), 0, low / 2, 0), mesh(cube(w * 0.7, low * 0.35, 0.004), glass, 0, low * 0.6, d * 0.36, false));
    g.add(mesh(cube(w * 0.24, h * 0.7, w * 0.24), paint("#b8c1c9"), -w * 0.2, h * 0.35, -d * 0.1), mesh(rod(w * 0.21, w * 0.17, h * 0.16, 8), glass, -w * 0.2, h * 0.78, -d * 0.1), mesh(rod(w * 0.22, w * 0.22, h * 0.03, 8), paint("#59636d"), -w * 0.2, h * 0.875, -d * 0.1));
    g.add(mesh(rod(0.002, 0.002, h * 0.1, 5), paint("#d9dee3"), -w * 0.2, h * 0.94, -d * 0.1));
  } else { // substation
    const grey = paint("#7f8b96", 0.5, 0.4), brown = paint("#8c4f2f");
    for (const x of [-0.24, 0.24]) {
      g.add(mesh(cube(w * 0.3, h * 0.42, d * 0.4), grey, x * w, h * 0.21, 0));
      for (const z of [-0.1, 0, 0.1]) g.add(mesh(rod(w * 0.02, w * 0.03, h * 0.2, 7), brown, x * w, h * 0.52, z * d));
    }
    for (const x of [-0.44, 0.44]) g.add(mesh(cube(w * 0.03, h * 0.95, w * 0.03), grey, x * w, h * 0.475, 0));
    g.add(mesh(cube(w * 0.91, h * 0.04, w * 0.03), grey, 0, h * 0.93, 0));
  }
  return g;
}

/** Everything in `s`, in drawing units: `place` turns metres into them and `k` is the scale. */
export function buildProps(s: Scenery, cell: number, k: number, width: number, height: number, place: (x: number, y: number) => THREE.Vector3) {
  const g = new THREE.Group(), u = cell * k;
  const o = new THREE.Object3D();
  const many = <T,>(geo: THREE.BufferGeometry, mat: THREE.Material, items: T[], put: (q: T) => void, shadow = false) => {
    if (!items.length) { geo.dispose(); mat.dispose(); return; }
    const m = new THREE.InstancedMesh(geo, mat, items.length);
    items.forEach((q, i) => { o.position.set(0, 0, 0); o.rotation.set(0, 0, 0); o.scale.set(1, 1, 1); put(q); o.updateMatrix(); m.setMatrixAt(i, o.matrix); });
    m.castShadow = shadow;
    m.receiveShadow = true;
    m.frustumCulled = false;
    g.add(m);
  };
  const spot = (y = 0) => (q: [number, number]) => { o.position.copy(place(q[0], q[1])).setY(y); };
  const strip = (y: number) => (q: Strip) => { o.position.copy(place(q.x, q.y)).setY(y); o.rotation.y = q.along ? 0 : Math.PI / 2; };
  const mixed = () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.6, metalness: 0.1 });
  const flat = (color: string) => new THREE.MeshBasicMaterial({ color });

  many(cube(u * 1.12, 0.008, u * 0.12), paint("#b9bfc5"), s.kerbs, strip(0.003));
  many(cube(u * 0.5, 0.002, u * 0.07), flat("#f5cf2f"), s.dashes, strip(0.002));
  const bars = s.zebras.flatMap((z) => { const n = Math.round((z.width / cell) * 4); return Array.from({ length: n }, (_, i) => { const e = ((i + 0.5) / n - 0.5) * z.width; return { ...z, x: z.x + (z.along ? 0 : e), y: z.y + (z.along ? e : 0) }; }); });
  many(cube(u * 0.34, 0.002, u * 0.12), flat("#eef2f5"), bars, strip(0.002));
  many(mergeGeometries([[-0.42, 0.84, 0.04], [0.42, 0.84, 0.04]].map(([z, l, w]) => part(cube(u * l, 0.002, u * w), "#dfe5ea", at(0, 0, u * z)))), new THREE.MeshBasicMaterial({ vertexColors: true }), s.bays, strip(0.002));

  const H = 0.62 * u; // height of a traffic light; lamps are a little taller
  many(mergeGeometries([part(rod(u * 0.02, u * 0.03, H, 6), "#3b434b", at(0, H / 2, 0)), part(cube(u * 0.1, u * 0.24, u * 0.1), "#1b2026", at(0, H, 0)),
    ...["#ff4d4d", "#ffc53d", "#3ddc84"].flatMap((c, i) => [0, 1].map((side) => part(new THREE.SphereGeometry(u * 0.034, 8, 6), c, (q) => { q.translate(0, H + u * (0.075 - i * 0.075), u * 0.055); if (side) q.rotateY(Math.PI / 2); })))]), mixed(), s.lights, spot(), true);
  many(mergeGeometries([part(rod(u * 0.014, u * 0.022, H * 1.3, 6), "#59636d", at(0, H * 0.65, 0)), part(new THREE.SphereGeometry(u * 0.055, 10, 8), "#fff1b8", at(0, H * 1.32, 0))]), mixed(), s.lamps, spot(), true);
  const t = Math.min(u / 0.15, 1);
  many(mergeGeometries([part(new THREE.ConeGeometry(0.034, 0.06, 8), "#2f7d3b", at(0, 0.055, 0)), part(new THREE.ConeGeometry(0.026, 0.05, 8), "#3a9148", at(0, 0.088, 0)), part(rod(0.006, 0.008, 0.03, 6), "#6b4a2b", at(0, 0.015, 0))]), mixed(), s.trees,
    (q) => { spot()(q); const v = 0.75 + 0.45 * ((Math.abs(Math.sin(q[0] * 91.7 + q[1] * 47.3)) * 10) % 1); o.scale.setScalar(v * t); }, true);

  const water = () => paint("#2f6fb5", 0.15, 0.2);
  for (const [x, y] of s.ponds) {
    const e = new THREE.Shape();
    for (let a = 0; a <= 40; a++) { const v = (a / 40) * Math.PI * 2, r = 0.13 * (1 + 0.18 * Math.sin(2 * v + 1) + 0.1 * Math.sin(3 * v)); if (a) e.lineTo(Math.cos(v) * r, Math.sin(v) * r); else e.moveTo(r, 0); }
    const pond = mesh(new THREE.ShapeGeometry(e), water(), 0, 0, 0, false);
    pond.rotation.x = -Math.PI / 2;
    pond.position.copy(place(x, y)).setY(0.003);
    g.add(pond);
  }
  const slab = (x: number, y: number, w: number, d: number, h: number, mat: THREE.Material) => { const v = place(x, y); g.add(mesh(cube(w * k, h, d * k), mat, v.x, h / 2, v.z, false)); };
  for (const r of s.rivers) {
    slab((r.x0 + r.x1) / 2, height / 2, r.x1 - r.x0 + 0.5 * cell, height, 0.003, paint("#c9b98a"));
    slab((r.x0 + r.x1) / 2, height / 2, r.x1 - r.x0, height, 0.006, water());
  }
  if (s.sea !== null) {
    slab(width / 2, (s.sea + height) / 2, width, height - s.sea, 0.004, water());
    slab(width / 2, s.sea - 0.2 * cell, width, 0.4 * cell, 0.022, paint("#a9b0b6"));
  }
  for (const r of s.tracks) slab(r.x, r.y, r.w, r.h, 0.0025, paint("#b3a283", 0.95));

  // two tables of solar panels per cell, tilted to the south
  many(mergeGeometries([-0.24, 0.26].flatMap((z) => [
    part(cube(u * 0.92, u * 0.03, u * 0.34), "#1d3f77", (q) => { q.rotateX(0.42); q.translate(0, u * 0.15, u * z); }),
    ...(s.panels.length < 1500 ? [-0.3, 0, 0.3] : []).map((x) => part(cube(u * 0.012, u * 0.032, u * 0.345), "#8fb1dd", (q) => { q.rotateX(0.42); q.translate(u * x, u * 0.151, u * z); })),
  ])), new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.3, metalness: 0.35 }), s.panels, spot(), s.panels.length < 1500);
  many(mergeGeometries([part(rod(u * 0.62, u * 0.62, 0.005, 28), "#39424b"), part(new THREE.TorusGeometry(u * 0.52, u * 0.04, 6, 32), "#f5cf2f", (q) => { q.rotateX(Math.PI / 2); q.translate(0, 0.003, 0); }),
    part(cube(u * 0.09, 0.003, u * 0.46), "#fff", at(-u * 0.16, 0.003, 0)), part(cube(u * 0.09, 0.003, u * 0.46), "#fff", at(u * 0.16, 0.003, 0)), part(cube(u * 0.26, 0.003, u * 0.08), "#fff", at(0, 0.003, 0))]), mixed(), s.pads, spot(0.003));

  const posts: [number, number][] = [];
  for (const ring of s.fences) for (let i = 1; i < ring.length; i++) {
    const [a, b] = [place(...ring[i - 1]), place(...ring[i])], long = a.distanceTo(b), n = Math.max(1, Math.round(long / (u * 0.9)));
    for (let j = 0; j < n; j++) posts.push([ring[i - 1][0] + ((ring[i][0] - ring[i - 1][0]) * j) / n, ring[i - 1][1] + ((ring[i][1] - ring[i - 1][1]) * j) / n]);
    for (const y of [0.1, 0.22]) { const rail = mesh(cube(long, u * 0.02, u * 0.02), paint("#aeb8c2", 0.5, 0.4), (a.x + b.x) / 2, y * u, (a.z + b.z) / 2, false); rail.rotation.y = Math.abs(a.z - b.z) > Math.abs(a.x - b.x) ? Math.PI / 2 : 0; g.add(rail); }
  }
  many(rod(u * 0.018, u * 0.018, u * 0.28, 5), paint("#8b98a6", 0.5, 0.4), posts, spot(u * 0.14));

  // all plain parts of the buildings become one shape; walls with windows keep their picture
  const plain: THREE.BufferGeometry[] = [];
  for (const q of s.lots) {
    const house = building(q.kind, q.tint, q.w * k, q.h * k, q.top * k);
    house.position.copy(place(q.x, q.y)).setY(0.007);
    house.scale.y = 1 - 0.007 / (q.top * k);
    house.updateMatrixWorld(true);
    for (const m of [...house.children] as THREE.Mesh[]) {
      if (Array.isArray(m.material)) continue;
      const mat = m.material as THREE.MeshStandardMaterial;
      plain.push(part(m.geometry, `#${mat.color.getHexString()}`, (x) => { x.applyMatrix4(m.matrixWorld); }));
      mat.dispose();
      house.remove(m);
    }
    if (house.children.length) g.add(house);
  }
  if (plain.length) g.add(mesh(mergeGeometries(plain), mixed()));
  return g;
}
