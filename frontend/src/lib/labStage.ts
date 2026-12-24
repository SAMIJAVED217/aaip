// The 3D picture of a solver-lab run: a small town (or a survey site), the vehicles and their timed paths.
// Positions and heights of vehicles, roads, buildings and paths come from the problem and the plan. Trees, ponds and the
// look of the buildings are decoration; no building is drawn higher than the solver assumes.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Line2 } from "three/examples/jsm/lines/Line2.js";
import { LineGeometry } from "three/examples/jsm/lines/LineGeometry.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { LabResult, Scene as Problem } from "@/components/domain/LabScene";
import { pointAt, teamColor, tooClose, type TimedPoint } from "./team";

const SIZE = 4.2; // towns are drawn in metres; survey sites are scaled down to this many units
const WHEEL = 0.017;

type Craft = { tag: THREE.Object3D; heading: number; tilt: number; rotor: number; wheel: number };
type Trail = { whole: Line2; line: Line2; times: number[] };

const inRing = (x: number, y: number, ring: [number, number][]) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [a, b] = [ring[i], ring[j]];
    if (a[1] > y !== b[1] > y && x < ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
};
/** The first ring of a polygon is its outline, the others are holes. */
const inside = (x: number, y: number, polys: [number, number][][][]) => polys.some((p) => p.reduce((n, r) => n + (inRing(x, y, r) ? 1 : 0), 0) % 2 === 1);

const paint = (color: string | number, rough = 0.85, metal = 0) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });

function mesh(geo: THREE.BufferGeometry, mat: THREE.Material, x = 0, y = 0, z = 0, shadow = true) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z);
  m.castShadow = shadow;
  m.receiveShadow = true;
  return m;
}

function label(text: string, color: string) {
  const c = document.createElement("canvas");
  c.width = c.height = 96;
  const g = c.getContext("2d")!;
  g.fillStyle = color;
  g.beginPath(); g.arc(48, 48, 42, 0, Math.PI * 2); g.fill();
  g.lineWidth = 5; g.strokeStyle = "#0a1626"; g.stroke();
  g.fillStyle = "#06121f"; g.font = "bold 50px sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, 48, 51);
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map, depthTest: false }));
  s.scale.setScalar(0.085);
  s.renderOrder = 10;
  return s;
}

/** Paints a shape in one colour, so that many shapes can be joined and drawn together. */
function part(geo: THREE.BufferGeometry, color: string, move: (g: THREE.BufferGeometry) => void = () => {}) {
  const g = geo.index ? geo.toNonIndexed() : geo;
  move(g);
  const c = new THREE.Color(color), n = g.attributes.position.count, rgb = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) rgb.set([c.r, c.g, c.b], i * 3);
  g.setAttribute("color", new THREE.BufferAttribute(rgb, 3));
  g.deleteAttribute("uv");
  return g;
}

const ARMS = [0, 1, 2, 3].map((k) => { const a = Math.PI / 4 + (k * Math.PI) / 2; return { a, x: Math.cos(a) * 0.046, z: Math.sin(a) * 0.046 }; });

/**
 * All vehicles of a run, drawn with a handful of draw calls however many there are. Each is a Crazyflie quadcopter,
 * 13 cm across with rotors like the real one, on the two-wheel base of the paper's flying car.
 */
class Fleet {
  readonly group = new THREE.Group();
  private frame: THREE.InstancedMesh; private paint: THREE.InstancedMesh;
  private rotors: THREE.InstancedMesh; private blur: THREE.InstancedMesh; private wheels: THREE.InstancedMesh;
  private halo: THREE.InstancedMesh; private alarm: THREE.InstancedMesh; private drop: THREE.InstancedMesh;
  private deck: number;

  constructor(colors: string[], private drives: boolean) {
    const n = colors.length, deck = (this.deck = drives ? 0.034 : 0.016);
    const [black, steel, dark] = ["#15191d", "#c4ccd4", "#22272c"];
    const box = (x: number, y: number, z: number) => new THREE.BoxGeometry(x, y, z), rod = (r0: number, r1: number, h: number, k = 12) => new THREE.CylinderGeometry(r0, r1, h, k);
    const at = (x: number, y: number, z: number) => (g: THREE.BufferGeometry) => { g.translate(x, y, z); };
    const frame = [part(box(0.032, 0.003, 0.032), black, at(0, deck, 0)), part(box(0.034, 0.008, 0.018), steel, at(0, deck + 0.0065, 0)), part(box(0.003, 0.004, 0.012), "#39ff88", at(0.018, deck + 0.002, 0))];
    const paint = [part(box(0.02, 0.0012, 0.0185), "#fff", at(0, deck + 0.011, 0))];
    for (const { a, x, z } of ARMS) {
      frame.push(part(box(0.05, 0.003, 0.007), black, (g) => { g.rotateY(-a); g.translate(x / 2, deck, z / 2); }), part(rod(0.0045, 0.0045, 0.017), steel, at(x, deck + 0.004, z)));
      paint.push(part(rod(0.0058, 0.0048, 0.006), "#fff", at(x, deck - 0.004, z)));
    }
    if (drives) {
      frame.push(part(box(0.03, 0.01, 0.034), dark, at(0, 0.024, 0)), part(new THREE.SphereGeometry(0.0055, 10, 8), steel, at(-0.021, 0.0055, 0)), part(rod(0.0022, 0.0022, 0.018, 6), dark, at(-0.021, 0.018, 0)));
    }
    const upright = (g: THREE.BufferGeometry) => { g.rotateX(Math.PI / 2); };
    const wheel = [part(rod(WHEEL, WHEEL, 0.007, 22), "#0b0d0f", upright), part(rod(0.0095, 0.0095, 0.0078, 14), "#dfe5ea", upright), part(box(0.004, 0.0084, 0.026), "#5b6570", upright)];
    const blades = [part(box(0.045, 0.0009, 0.0055), "#2b3138"), part(rod(0.002, 0.002, 0.004, 6), dark)];
    const solid = () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.55, metalness: 0.15 });
    const glow = (o: THREE.MeshBasicMaterialParameters) => new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, ...o });
    const flat = (g: THREE.BufferGeometry) => { g.rotateX(-Math.PI / 2); return g; };
    const make = (geo: THREE.BufferGeometry, mat: THREE.Material, count: number, shadow = false) => {
      const m = new THREE.InstancedMesh(geo, mat, count);
      m.castShadow = shadow;
      m.frustumCulled = false;
      this.group.add(m);
      return m;
    };
    this.frame = make(mergeGeometries(frame), solid(), n, true);
    this.paint = make(mergeGeometries(paint), solid(), n);
    this.rotors = make(mergeGeometries(blades), solid(), 4 * n, true);
    this.wheels = make(mergeGeometries(wheel), solid(), drives ? 2 * n : 0, true);
    this.blur = make(flat(new THREE.CircleGeometry(0.0235, 24)), glow({ color: "#dbeafe", opacity: 0.3 }), 4 * n);
    // a coloured disc makes the small vehicle easy to find from far away
    this.halo = make(flat(new THREE.CircleGeometry(0.068, 28)), glow({ opacity: 0.6 }), n);
    this.alarm = make(new THREE.SphereGeometry(0.1, 20, 14), glow({ color: "#ff3b3b", opacity: 0.35, side: THREE.FrontSide }), n);
    this.drop = make(new THREE.CylinderGeometry(0.0025, 0.0025, 1, 6), glow({ opacity: 0.55 }), n);
    colors.forEach((c, i) => { for (const m of [this.paint, this.halo, this.drop]) m.setColorAt(i, new THREE.Color(c)); });
  }

  place(i: number, v: THREE.Vector3, scale: number, c: Craft, s: { flying: boolean; high: boolean; near: boolean; halo: boolean }) {
    const none = new THREE.Matrix4().makeScale(0, 0, 0);
    const root = new THREE.Matrix4().compose(v, new THREE.Quaternion().setFromEuler(new THREE.Euler(0, c.heading, c.tilt, "YXZ")), new THREE.Vector3(scale, scale, scale));
    const local = (x: number, y: number, z: number, turn: THREE.Euler) => root.clone().multiply(new THREE.Matrix4().makeRotationFromEuler(turn).setPosition(x, y, z));
    this.frame.setMatrixAt(i, root);
    this.paint.setMatrixAt(i, root);
    ARMS.forEach(({ x, z }, k) => {
      const m = local(x, this.deck + 0.0145, z, new THREE.Euler(0, k % 2 ? c.rotor : -c.rotor, 0));
      this.rotors.setMatrixAt(4 * i + k, m);
      this.blur.setMatrixAt(4 * i + k, s.flying ? m : none);
    });
    if (this.drives) [-1, 1].forEach((side, k) => this.wheels.setMatrixAt(2 * i + k, local(0, WHEEL, side * 0.023, new THREE.Euler(0, 0, c.wheel))));
    const here = (y: number, size: number) => new THREE.Matrix4().makeScale(size, size, size).setPosition(v.x, v.y + y * size, v.z);
    this.halo.setMatrixAt(i, s.halo ? here(0.0075, scale) : none);
    this.alarm.setMatrixAt(i, s.near ? here(0.03, scale) : none);
    this.drop.setMatrixAt(i, s.high ? new THREE.Matrix4().makeScale(1, Math.max(0.001, v.y), 1).setPosition(v.x, v.y / 2, v.z) : none);
  }

  done() {
    for (const m of [this.frame, this.paint, this.rotors, this.blur, this.wheels, this.halo, this.alarm, this.drop]) m.instanceMatrix.needsUpdate = true;
  }
}

function windows(wall: string) {
  const c = document.createElement("canvas");
  c.width = 64; c.height = 96;
  const g = c.getContext("2d")!;
  g.fillStyle = wall; g.fillRect(0, 0, 64, 96);
  for (let y = 0; y < 5; y++) for (let x = 0; x < 4; x++) { g.fillStyle = (x * 7 + y * 3) % 5 < 2 ? "#ffe39a" : "#33475c"; g.fillRect(6 + x * 14, 8 + y * 18, 9, 11); }
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  return new THREE.MeshStandardMaterial({ map, roughness: 0.8 });
}

function building(kind: number, w: number, d: number, h: number) {
  const g = new THREE.Group();
  if (kind % 3 === 0) { // tower
    const top = paint("#8b929a");
    const side = windows("#a7adb4");
    g.add(new THREE.Mesh(new THREE.BoxGeometry(w * 0.7, h * 0.96, d * 0.7), [side, side, top, top, side, side]));
    g.children[0].position.y = h * 0.48;
    g.children[0].castShadow = true;
    g.add(mesh(new THREE.BoxGeometry(w * 0.2, h * 0.04, d * 0.2), top, 0, h * 0.98, 0));
  } else { // house with a pitched roof
    const [ww, dd, wall] = [w * 0.78, d * 0.66, h * 0.5];
    g.add(mesh(new THREE.BoxGeometry(ww, wall, dd), paint(kind % 3 === 1 ? "#efe0c2" : "#c9d3db"), 0, wall / 2, 0));
    const s = new THREE.Shape([new THREE.Vector2(-dd * 0.6, 0), new THREE.Vector2(dd * 0.6, 0), new THREE.Vector2(0, h * 0.42)]);
    const roof = mesh(new THREE.ExtrudeGeometry(s, { depth: ww * 1.1, bevelEnabled: false }), paint(kind % 3 === 1 ? "#a63f32" : "#7a4a34"), -ww * 0.55, wall, 0);
    roof.rotation.y = Math.PI / 2;
    g.add(roof, mesh(new THREE.BoxGeometry(ww * 0.16, wall * 0.6, 0.004), paint("#5a3a24"), 0, wall * 0.3, dd / 2));
  }
  return g;
}

export class LabStage {
  private renderer: THREE.WebGLRenderer;
  private camera = new THREE.PerspectiveCamera(38, 16 / 9, 0.02, 60);
  private world = new THREE.Scene();
  private controls: OrbitControls;
  private fixed = new THREE.Group();
  private plan = new THREE.Group();
  private search = new THREE.Group();
  private attempt = new THREE.Group();
  private tried = new Map<string, { path: number[][]; group: THREE.Group }>();
  private watch = new THREE.Group();
  private crafts: Craft[] = [];
  private fleet: Fleet | null = null;
  private extent = 1; // size of the scene relative to the 4.2 m town
  private sun: THREE.DirectionalLight;
  private trails: Trail[] = [];
  private marks: THREE.Object3D[] = [];
  private zones: { fill: THREE.MeshStandardMaterial; from: number; until: number }[] = [];
  private ground: THREE.InstancedMesh | null = null;
  private groundShown = "";
  private lineMats = new Set<LineMaterial>();
  private raf = 0;
  private last = performance.now();
  private shownT = 0;
  private k = 1;
  private problem: Problem | null = null;
  private result: LabResult | null = null;
  private watcher: ResizeObserver;
  /** Set by the page on every render. */
  state = { t: 0, playing: false, follow: -1 };
  private followed = -1;

  constructor(private host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    host.appendChild(this.renderer.domElement);
    this.world.background = new THREE.Color("#1d2430");
    this.world.add(new THREE.HemisphereLight("#eaf3ff", "#5b6a4a", 1.7), this.fixed, this.plan, this.search, this.attempt, this.watch);
    const sun = new THREE.DirectionalLight("#fff3da", 2.6);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.normalBias = 0.01;
    this.world.add(sun, sun.target);
    this.sun = sun;
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    Object.assign(this.controls, { enableDamping: true, maxPolarAngle: Math.PI * 0.485, minDistance: 0.35, maxDistance: 12 });
    this.watcher = new ResizeObserver(() => this.resize());
    this.watcher.observe(host);
    this.resize();
    const loop = (now: number) => { this.raf = requestAnimationFrame(loop); this.frame(Math.min(0.1, (now - this.last) / 1000)); this.last = now; };
    this.raf = requestAnimationFrame(loop);
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.watcher.disconnect();
    this.controls.dispose();
    this.clear(this.world);
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }

  private clear(group: THREE.Object3D) {
    group.traverse((o) => {
      const m = o as THREE.Mesh;
      if ((o as THREE.InstancedMesh).isInstancedMesh) (o as THREE.InstancedMesh).dispose();
      m.geometry?.dispose();
      for (const mat of m.material ? [m.material].flat() : []) {
        (mat as THREE.MeshStandardMaterial).map?.dispose();
        mat.dispose();
        this.lineMats.delete(mat as unknown as LineMaterial);
      }
    });
    group.clear();
  }

  private resize() {
    const { clientWidth: w, clientHeight: h } = this.host;
    if (!w || !h) return;
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.lineMats.forEach((m) => m.resolution.set(w, h));
  }

  /** Metres in the problem to drawing units: x to the right, height up, y away from the viewer. */
  private at(x: number, y: number, z = 0) {
    const p = this.problem!;
    return new THREE.Vector3((x - p.width / 2) * this.k, z * this.k, (p.height / 2 - y) * this.k);
  }

  private flat(polys: [number, number][][][], mat: THREE.Material, y: number, height = 0) {
    const shapes = polys.map((rings) => {
      const [outer, ...holes] = rings.map((r) => r.map(([a, b]) => { const v = this.at(a, b); return new THREE.Vector2(v.x, -v.z); }));
      const s = new THREE.Shape(outer);
      s.holes.push(...holes.map((h) => new THREE.Path(h)));
      return s;
    });
    const m = mesh(height ? new THREE.ExtrudeGeometry(shapes, { depth: height, bevelEnabled: false }) : new THREE.ShapeGeometry(shapes), mat, 0, y, 0, height > 0);
    m.rotation.x = -Math.PI / 2;
    return m;
  }

  private line(points: THREE.Vector3[], color: string, width: number, opacity: number) {
    const mat = new LineMaterial({ color, linewidth: width, transparent: true, opacity, depthWrite: opacity === 1 });
    mat.resolution.set(this.host.clientWidth || 1, this.host.clientHeight || 1);
    this.lineMats.add(mat);
    const geo = new LineGeometry();
    geo.setPositions(points.flatMap((p) => [p.x, p.y, p.z]));
    const l = new Line2(geo, mat);
    l.frustumCulled = false;
    return l;
  }

  private light() {
    const e = this.extent, r = 2.7 * e;
    this.sun.position.set(-2.2, 4.5, 2.6).multiplyScalar(e);
    Object.assign(this.sun.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 0.5 * e, far: 12 * e });
    this.sun.shadow.camera.updateProjectionMatrix();
  }

  overview() {
    this.state.follow = this.followed = -1;
    this.controls.target.set(0, 0.05, 0.1 * this.extent);
    this.camera.position.set(-1, 2.75, 3.75).multiplyScalar(this.extent > 1.2 ? this.extent * 0.9 : this.extent);
    this.controls.maxDistance = 12 * Math.max(1, this.extent);
    this.controls.update();
  }

  setProblem(p: Problem) {
    this.clear(this.fixed); this.clear(this.plan); this.forget(); this.clear(this.watch);
    this.problem = p;
    this.result = null;
    this.trails = [];
    this.marks = [];
    this.ground = null;
    this.zones = [];
    const cars = p.drones.some((d) => d.drives);
    this.k = cars ? 1 : SIZE / Math.max(p.width, p.height);
    this.extent = Math.max((p.width * this.k) / 4.2, (p.height * this.k) / 2.7);
    this.light();
    const rect = (m = 0): [number, number][][][] => [[[[-m, -m], [p.width + m, -m], [p.width + m, p.height + m], [-m, p.height + m]]]];
    this.fixed.add(this.flat(rect(p.cell_m * 0.6), paint("#4c3a2a"), -0.062, 0.05));
    this.fixed.add(this.flat(rect(), paint(cars ? "#5fae4b" : "#5d7a4c"), -0.004));
    const solid = p.obstacles.filter((o) => !o.air_only), closed = p.obstacles.filter((o) => o.air_only);
    for (const o of closed) this.fixed.add(this.flat(o.rings, paint("#d99a45"), -0.002));
    if (p.roads.length) this.roads(p);
    if (p.zones) this.city(p);
    else solid.forEach((o, i) => this.block(o, i, p));
    for (const l of Object.values(p.lanes)) this.fixed.add(this.line(l.map(([x, y]) => this.at(x, y, 0).setY(0.006)), "#e8edf2", 1.5, 0.55));
    if (cars) this.scenery(p, solid.flatMap((o) => o.rings), closed.flatMap((o) => o.rings));
    this.fleet = new Fleet(p.drones.map((_, i) => teamColor(i)), cars);
    this.fixed.add(this.fleet.group);
    this.crafts = p.drones.map((d, i) => {
      const goal = new THREE.Mesh(new THREE.RingGeometry(0.045, 0.06, 4, 1, Math.PI / 4), new THREE.MeshBasicMaterial({ color: teamColor(i), side: THREE.DoubleSide }));
      goal.rotation.x = -Math.PI / 2;
      goal.position.copy(this.at(d.goal[0], d.goal[1], p.zones ? d.goal[2] : 0)).y += 0.005;
      const tag = label(String(i + 1), teamColor(i));
      this.fixed.add(goal, tag);
      return { tag, heading: 0, tilt: 0, rotor: 0.6, wheel: 0 };
    });
    this.overview();
  }

  /** Buildings as solid boxes, hubs, and blocks of air that are closed for some time. */
  private city(p: Problem) {
    const wall = windows("#aab4bf"), roof = paint("#7d8792"), unit = new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0);
    const boxes = new THREE.InstancedMesh(unit, [wall, wall, roof, roof, wall, wall], p.obstacles.length);
    boxes.castShadow = boxes.receiveShadow = true;
    boxes.frustumCulled = false;
    p.obstacles.forEach((o, i) => {
      const [[x0, y0], , [x1, y1]] = o.rings[0][0], v = this.at((x0 + x1) / 2, (y0 + y1) / 2);
      boxes.setMatrixAt(i, new THREE.Matrix4().makeScale((x1 - x0) * this.k, o.top_m! * this.k, (y1 - y0) * this.k).setPosition(v));
      boxes.setColorAt(i, new THREE.Color(["#ffffff", "#e9dcc6", "#cfdbe8", "#dccfc4"][i % 4]));
    });
    this.fixed.add(boxes);
    for (const h of p.hubs ?? []) {
      this.fixed.add(this.flat(h, paint("#1f8f83"), 0.001));
      this.fixed.add(this.line(h[0][0].map(([x, y]) => this.at(x, y).setY(0.004)), "#5eead4", 3, 1));
    }
    for (const z of p.zones ?? []) {
      const fill = new THREE.MeshStandardMaterial({ color: "#f0605d", transparent: true, opacity: 0, depthWrite: false });
      const block = this.flat(z.rings, fill, 0.001, z.top_m * this.k);
      block.castShadow = block.receiveShadow = false;
      this.fixed.add(block);
      for (const y of [0.004, z.top_m * this.k]) this.fixed.add(this.line(z.rings[0][0].map(([a, b]) => this.at(a, b).setY(y)), "#ff8a80", 2, 0.8));
      this.zones.push({ fill, from: z.from_s, until: z.until_s });
    }
  }

  private roads(p: Problem) {
    this.fixed.add(this.flat(p.roads, paint("#34383e", 0.95), 0));
    for (const ring of p.roads.flat()) this.fixed.add(this.line(ring.map(([x, y]) => this.at(x, y).setY(0.002)), "#dfe5ea", 1.6, 0.8));
    // yellow dashes along the middle of streets that are one or two cells wide
    const c = p.cell_m, n = Math.round(p.width / c), m = Math.round(p.height / c);
    const map = Array.from({ length: n * m }, (_, q) => inside(((q % n) + 0.5) * c, (Math.floor(q / n) + 0.5) * c, p.roads));
    const road = (i: number, j: number) => i >= 0 && j >= 0 && i < n && j < m && map[j * n + i];
    const span = (i: number, j: number, di: number, dj: number) => {
      let [a, b] = [0, 0];
      while (road(i - (a + 1) * di, j - (a + 1) * dj)) a++;
      while (road(i + (b + 1) * di, j + (b + 1) * dj)) b++;
      return [a, b];
    };
    const dashes: [number, number, boolean][] = [];
    for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {
      if (!road(i, j)) continue;
      for (const along of [true, false]) {
        const [di, dj] = along ? [0, 1] : [1, 0];
        const [a, b] = span(i, j, di, dj);
        if (a !== 0 || b > 1) continue; // start of a narrow cross-section only
        const same = [-1, 1].every((s) => { const [x, y] = [i + s * dj, j + s * di]; if (!road(x, y)) return false; const [e, f] = span(x, y, di, dj); return e === 0 && f === b; });
        if (same) dashes.push([(i + 0.5 + (di * b) / 2) * c, (j + 0.5 + (dj * b) / 2) * c, along]);
      }
    }
    const inst = new THREE.InstancedMesh(new THREE.BoxGeometry(c * this.k * 0.5, 0.002, 0.012), new THREE.MeshBasicMaterial({ color: "#f5cf2f" }), dashes.length);
    const o = new THREE.Object3D();
    dashes.forEach(([x, y, along], i) => { o.position.copy(this.at(x, y)).setY(0.002); o.rotation.y = along ? 0 : Math.PI / 2; o.updateMatrix(); inst.setMatrixAt(i, o.matrix); });
    this.fixed.add(inst);
  }

  private block(o: Problem["obstacles"][number], i: number, p: Problem) {
    const top = p.levels_m[p.levels_m.length - 1];
    if (o.top_m === null) {
      this.fixed.add(this.flat(o.rings, new THREE.MeshStandardMaterial({ color: "#f0605d", transparent: true, opacity: 0.32, depthWrite: false }), 0.001, top * this.k * 1.25));
      return;
    }
    const pts = o.rings[0][0], xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const boxy = pts.every(([x, y]) => (x === x0 || x === x1) && (y === y0 || y === y1));
    if (!boxy) { this.fixed.add(this.flat(o.rings, paint("#8b98a6"), 0, o.top_m * this.k)); return; }
    this.fixed.add(this.flat(o.rings, paint("#7fb069"), 0.001, 0.006));
    const lot = Math.max(2 * p.cell_m, Math.max(x1 - x0, y1 - y0) / 3), nx = Math.max(1, Math.round((x1 - x0) / lot)), ny = Math.max(1, Math.round((y1 - y0) / lot));
    for (let a = 0; a < nx; a++) for (let b = 0; b < ny; b++) {
      const house = building(i + a * 2 + b, ((x1 - x0) / nx) * this.k, ((y1 - y0) / ny) * this.k, o.top_m * this.k);
      house.position.copy(this.at(x0 + ((a + 0.5) * (x1 - x0)) / nx, y0 + ((b + 0.5) * (y1 - y0)) / ny)).setY(0.007);
      house.scale.y = 1 - 0.007 / (o.top_m * this.k);
      this.fixed.add(house);
    }
  }

  private scenery(p: Problem, blocks: [number, number][][][], closed: [number, number][][][]) {
    const c = p.cell_m, free: [number, number][] = [], air: THREE.Vector3[] = [];
    for (let x = c / 2; x < p.width; x += c) for (let y = c / 2; y < p.height; y += c) {
      if (!inside(x, y, closed)) for (const z of p.levels_m) air.push(this.at(x, y, z));
      if (!inside(x, y, blocks) && !inside(x, y, p.roads)) free.push([x, y]);
    }
    // places in the air that the planner may use, as in the paper's figures
    const dots = new THREE.InstancedMesh(new THREE.BoxGeometry(0.011, 0.011, 0.011), new THREE.MeshBasicMaterial({ color: "#b8c4d2", transparent: true, opacity: 0.55 }), air.length);
    air.forEach((q, i) => dots.setMatrixAt(i, new THREE.Matrix4().setPosition(q)));
    this.fixed.add(dots);
    const key = (x: number, y: number) => `${Math.round(x / c - 0.5)},${Math.round(y / c - 0.5)}`, open = new Set(free.map(([x, y]) => key(x, y)));
    const clear = ([x, y]: [number, number]) => [-1, 0, 1].every((a) => [-1, 0, 1].every((b) => open.has(key(x + a * c, y + b * c))));
    const ponds: [number, number][] = [];
    for (const q of free) if (ponds.length < 3 * Math.max(1, Math.round(this.extent)) && clear(q) && ponds.every((o) => Math.hypot(o[0] - q[0], o[1] - q[1]) > 4 * c)) ponds.push(q);
    for (const [x, y] of ponds) {
      const s = new THREE.Shape();
      for (let a = 0; a <= 40; a++) { const u = (a / 40) * Math.PI * 2, r = 0.13 * (1 + 0.18 * Math.sin(2 * u + 1) + 0.1 * Math.sin(3 * u)); if (a) s.lineTo(Math.cos(u) * r, Math.sin(u) * r); else s.moveTo(r, 0); }
      const pond = mesh(new THREE.ShapeGeometry(s), paint("#2f6fb5", 0.15, 0.2), 0, 0, 0, false);
      pond.rotation.x = -Math.PI / 2;
      pond.position.copy(this.at(x, y)).setY(0.003);
      this.fixed.add(pond);
    }
    const spots = free.filter(([x, y], i) => (i * 37) % 7 === 0 && ponds.every((q) => Math.hypot(q[0] - x, q[1] - y) > 2 * c));
    const leaf = new THREE.InstancedMesh(new THREE.ConeGeometry(0.032, 0.095, 9), paint("#2f7d3b"), spots.length), trunk = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.006, 0.008, 0.03, 6), paint("#6b4a2b"), spots.length);
    leaf.castShadow = trunk.castShadow = true;
    spots.forEach(([x, y], i) => { const v = this.at(x, y); leaf.setMatrixAt(i, new THREE.Matrix4().setPosition(v.x, 0.073, v.z)); trunk.setMatrixAt(i, new THREE.Matrix4().setPosition(v.x, 0.015, v.z)); });
    this.fixed.add(leaf, trunk);
  }

  /** Places a path passes, cell by cell, with a small sideways shift so that paths on one street stay visible. */
  private route(path: number[][], i: number) {
    const p = this.problem!, stops: { q: number[]; v: THREE.Vector3 }[] = [], shift = ((i % 5) - 2) * 0.007;
    const lift = (q: number[]) => { const v = this.at(q[1], q[2], q[3]); return v.set(v.x + shift, v.y + (q[3] > 0 ? 0.03 : 0.008), v.z + shift); };
    path.forEach((b, n) => {
      const a = path[n - 1];
      if (a) {
        const cells = Math.max(Math.abs(b[1] - a[1]), Math.abs(b[2] - a[2])) / p.cell_m;
        const cuts = cells > 0.5 ? Array.from({ length: Math.round(cells) - 1 }, (_, s) => (s + 1) / Math.round(cells)) : p.levels_m.filter((z) => (z - a[3]) * (z - b[3]) < 0).map((z) => (z - a[3]) / (b[3] - a[3])).sort((x, y) => x - y);
        for (const u of cuts) { const q = a.map((x, s) => x + u * (b[s] - x)); stops.push({ q, v: lift(q) }); }
      }
      stops.push({ q: b, v: lift(b) });
    });
    return stops;
  }

  setResult(r: LabResult | null) {
    if (r === this.result || !this.problem) return;
    this.result = r;
    this.clear(this.plan); this.clear(this.watch);
    this.trails = [];
    this.marks = [];
    this.ground = null;
    this.groundShown = "";
    if (!r) return;
    this.forget();
    const many = r.drones.length > 20, marks: { v: THREE.Vector3; air: boolean; color: string }[] = [];
    r.drones.forEach((d, i) => {
      const color = teamColor(i), stops = this.route(d.path, i);
      const whole = this.line(stops.map((s) => s.v), color, many ? 1.2 : 2, many ? 0.3 : 0.45);
      this.plan.add(whole);
      // the part already travelled is drawn thicker; short pieces let it grow smoothly with time
      const fine: THREE.Vector3[] = [stops[0].v], times = [stops[0].q[0]];
      for (let n = 1; n < stops.length; n++) for (let s = 1; s <= 4; s++) { fine.push(stops[n - 1].v.clone().lerp(stops[n].v, s / 4)); times.push(stops[n - 1].q[0] + ((stops[n].q[0] - stops[n - 1].q[0]) * s) / 4); }
      const line = this.line(fine, color, many ? 3 : 5, 1);
      this.plan.add(line);
      this.trails.push({ whole, line, times });
      const seen = new Set<string>();
      for (const { q, v } of stops) { const id = v.toArray().map((x) => x.toFixed(3)).join(); if (!seen.has(id)) { seen.add(id); marks.push({ v, air: q[3] > 0, color }); } }
    });
    for (const air of [false, true]) {
      const some = marks.filter((m) => m.air === air), size = many ? 0.7 : 1;
      const inst = new THREE.InstancedMesh(air ? new THREE.SphereGeometry(0.0125 * size, 10, 7) : new THREE.BoxGeometry(0.018 * size, 0.006, 0.018 * size), new THREE.MeshBasicMaterial(), some.length);
      some.forEach((m, n) => { inst.setMatrixAt(n, new THREE.Matrix4().setPosition(m.v)); inst.setColorAt(n, new THREE.Color(m.color)); });
      inst.frustumCulled = false;
      this.plan.add(inst);
      this.marks.push(inst);
    }
    if (r.observe) {
      const o = r.observe, size = o.cell_m * this.k * 0.96;
      this.ground = new THREE.InstancedMesh(new THREE.BoxGeometry(size, 0.002, size), new THREE.MeshBasicMaterial({ color: "#2dd4bf", transparent: true, opacity: 0.42, depthWrite: false }), o.ground.length);
      this.ground.count = 0;
      this.ground.frustumCulled = false;
      this.plan.add(this.ground);
    }
    this.shownT = 0;
  }

  private forget() {
    this.clear(this.search);
    this.clear(this.attempt);
    this.tried.clear();
  }

  setSearch(seen: number[][], paths: Map<string, number[][]>, active: string | null) {
    if (this.result || !this.problem) return;
    this.clear(this.search);
    // lines are costly to build, so keep those that are still part of the picture
    for (const [id, old] of this.tried) if (paths.get(id) !== old.path) { this.clear(old.group); this.attempt.remove(old.group); this.tried.delete(id); }
    const index = (id: string) => Math.max(0, this.problem!.drones.findIndex((d) => d.id === id));
    if (seen.length) {
      const dots = new THREE.InstancedMesh(new THREE.SphereGeometry(0.014, 8, 6), new THREE.MeshBasicMaterial({ color: active ? teamColor(index(active)) : "#dfe5ea", transparent: true, opacity: 0.7 }), seen.length);
      seen.forEach((q, i) => dots.setMatrixAt(i, new THREE.Matrix4().setPosition(this.at(q[0], q[1], q[2] ?? 0).add(new THREE.Vector3(0, 0.02, 0)))));
      this.search.add(dots);
    }
    paths.forEach((path, id) => {
      if (path.length < 2 || this.tried.has(id)) return;
      const group = new THREE.Group();
      group.add(this.line(this.route(path, index(id)).map((s) => s.v), teamColor(index(id)), 3, 0.9));
      this.attempt.add(group);
      this.tried.set(id, { path, group });
    });
  }

  /** Direction of travel at time t, or of the last sideways move before it. */
  private direction(path: TimedPoint[], t: number) {
    let found: number | null = null;
    for (let i = 1; i < path.length; i++) {
      const [a, b] = [path[i - 1], path[i]];
      if (a[1] === b[1] && a[2] === b[2]) continue;
      if (a[0] > t && found !== null) break;
      found = Math.atan2(b[2] - a[2], b[1] - a[1]);
      if (a[0] > t) break;
    }
    return found ?? 0;
  }

  private frame(dt: number) {
    const p = this.problem;
    if (!p) { this.renderer.render(this.world, this.camera); return; }
    // the page's clock ticks 20 times a second; glide between its ticks
    this.shownT += (this.state.t - this.shownT) * Math.min(1, dt * 14);
    if (Math.abs(this.state.t - this.shownT) < 1e-3) this.shownT = this.state.t;
    const t = this.shownT, r = this.result;
    const now = p.drones.map((d, i) => (r ? pointAt(r.drones[i].path, t) : { a: d.start[0], b: d.start[1], z: d.start[2], moving: false }));
    // drones on a large site are drawn larger than life; in the city their size follows the real one
    const size = p.drones.map((d) => (d.drives ? 1 : d.radius_m ? 0.4 + 0.45 * d.radius_m : 1.5));
    for (const z of this.zones) z.fill.opacity = r && z.from <= t && t < z.until ? 0.34 : 0;
    this.crafts.forEach((c, i) => {
      const big = size[i];
      const q = now[i], v = this.at(q.a, q.b, q.z), path = r?.drones[i].path;
      const want = path ? this.direction(path, t) : 0;
      const turn = Math.atan2(Math.sin(want - c.heading), Math.cos(want - c.heading));
      c.heading += turn * Math.min(1, dt * 9);
      const next = path ? pointAt(path, t + 0.05) : q, sideways = q.moving && Math.hypot(next.a - q.a, next.b - q.b) > 1e-6;
      const flying = q.z > 0 || next.z > 0;
      c.tilt += ((flying && sideways ? -0.2 : 0) - c.tilt) * Math.min(1, dt * 8);
      if (flying) c.rotor += dt * 38;
      if (!flying && sideways && this.state.playing) c.wheel -= dt * 6;
      const close = this.state.follow === i, near = now.some((o, j) => j !== i && tooClose(p, i, j, q, o));
      this.fleet!.place(i, v, big, c, { flying, high: q.z > 0, near, halo: !close });
      c.tag.visible = !close;
      c.tag.position.set(v.x, v.y + 0.13 * big, v.z);
      c.tag.scale.setScalar(0.085 * Math.min(1.6, Math.max(0.8, this.extent)));
    });
    this.fleet!.done();
    const alone = this.trails.length > 20 && this.state.follow >= 0; // in a crowd, show the followed vehicle's path only
    this.trails.forEach(({ whole, line, times }, i) => {
      const shown = !alone || i === this.state.follow;
      let n = 0;
      while (n + 1 < times.length && times[n + 1] <= t) n++;
      line.geometry.instanceCount = n;
      line.visible = shown && n > 0;
      whole.visible = shown;
    });
    this.marks.forEach((m) => { m.visible = !alone; });
    if (r?.observe) this.observed(r.observe, t);
    this.track(now.map((q) => this.at(q.a, q.b, q.z)));
    this.controls.update();
    this.renderer.render(this.world, this.camera);
  }

  private observed(o: NonNullable<LabResult["observe"]>, t: number) {
    const live = o.posts.filter((s) => s.start_s <= t && t < s.end_s), done = o.posts.filter((s) => s.start_s <= t);
    const id = `${done.length}/${live.map((s) => s.drone + s.round).join()}`;
    if (id === this.groundShown || !this.ground) return;
    this.groundShown = id;
    const cells = [...new Set(done.flatMap((s) => s.sees))];
    cells.forEach((n, i) => this.ground!.setMatrixAt(i, new THREE.Matrix4().setPosition(this.at(o.ground[n][0], o.ground[n][1]).setY(0.009))));
    this.ground.count = cells.length;
    this.ground.instanceMatrix.needsUpdate = true;
    this.clear(this.watch);
    for (const s of live) {
      const color = teamColor(Math.max(0, this.problem!.drones.findIndex((d) => d.id === s.drone))), rad = o.range_m * this.k;
      const dome = new THREE.Mesh(new THREE.SphereGeometry(rad, 36, 12, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.08, side: THREE.DoubleSide, depthWrite: false }));
      const edge = new THREE.Mesh(new THREE.TorusGeometry(rad, 0.005, 6, 60), new THREE.MeshBasicMaterial({ color }));
      edge.rotation.x = Math.PI / 2;
      const both = new THREE.Group();
      both.add(dome, edge);
      both.position.copy(this.at(s.x, s.y)).setY(0.01);
      this.watch.add(both);
    }
  }

  private track(at: THREE.Vector3[]) {
    const f = this.state.follow, goal = at[f];
    if (!goal) { this.followed = -1; return; }
    if (this.followed !== f) { // move in close, keeping the viewing direction
      this.followed = f;
      const back = this.camera.position.clone().sub(this.controls.target).setLength(0.62);
      this.controls.target.copy(goal);
      this.camera.position.copy(goal).add(back);
      return;
    }
    const step = goal.clone().sub(this.controls.target);
    this.controls.target.add(step);
    this.camera.position.add(step);
  }
}
