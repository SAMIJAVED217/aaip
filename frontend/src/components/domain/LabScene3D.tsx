"use client";

import { useEffect, useRef, useState } from "react";
import type { LabResult, Scene } from "@/components/domain/LabScene";
import { LabStage } from "@/lib/labStage";
import { pointAt, type solverPicture, teamColor } from "@/lib/team";

type Props = { scene: Scene; result: LabResult | null; t: number; playing: boolean; picture: ReturnType<typeof solverPicture>; onUnsupported: () => void };

export default function LabScene3D({ scene, result, t, playing, picture, onUnsupported }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const stage = useRef<LabStage | null>(null);
  const [follow, setFollow] = useState(-1);
  const failed = useRef(onUnsupported);
  useEffect(() => { failed.current = onUnsupported; }, [onUnsupported]);

  useEffect(() => {
    try {
      stage.current = new LabStage(host.current!);
    } catch {
      failed.current(); // this browser has no WebGL
    }
    return () => { stage.current?.dispose(); stage.current = null; };
  }, []);
  useEffect(() => { stage.current?.setProblem(scene); }, [scene]);
  useEffect(() => { stage.current?.setResult(result); }, [scene, result]);
  const { seen, paths, active, repairs } = picture;
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `paths` is rebuilt on every render; its size, the repairs and the active vehicle say when it changed
  useEffect(() => { stage.current?.setSearch(seen, paths, active); }, [scene, result, seen, active, paths.size, repairs]);
  useEffect(() => { if (stage.current) Object.assign(stage.current.state, { t, playing, follow }); }, [t, playing, follow]);

  const cars = scene.drones.some((d) => d.drives);
  const mode = (i: number) => {
    if (!result) return "waiting";
    const q = pointAt(result.drones[i].path, t), goal = scene.drones[i].goal;
    if (scene.hubs && !q.moving && Math.hypot(q.a - goal[0], q.b - goal[1]) < 0.1) return "delivering";
    if (q.z > 0) return `flying ${cars ? q.z.toFixed(2) : q.z.toFixed(0)} m`;
    const watching = result.observe?.posts.some((p) => p.drone === scene.drones[i].id && p.start_s <= t && t < p.end_s);
    return watching ? "observing" : q.moving ? (cars ? "driving" : "taking off") : t >= result.drones[i].path[result.drones[i].path.length - 1][0] ? "arrived" : "waiting";
  };
  const chip = "flex items-center gap-1.5 rounded border px-2 py-1 text-[11.5px]";
  return (
    <div>
      <div ref={host} className="h-[min(62vh,560px)] min-h-72 w-full overflow-hidden rounded-md bg-[#1d2430]" role="img" aria-label="3D view of the test problem" data-testid="lab-3d" />
      <div className="flex max-h-32 flex-wrap items-center gap-1.5 overflow-y-auto px-1 pt-2" aria-label="Camera">
        <button type="button" className={`${chip} ${follow < 0 ? "border-accent" : "border-line"}`} onClick={() => { setFollow(-1); stage.current?.overview(); }}>Overview</button>
        {scene.drones.map((d, i) => (
          <button key={d.id} type="button" aria-pressed={follow === i} className={`${chip} ${follow === i ? "border-accent" : "border-line"}`} onClick={() => setFollow(i)} data-testid="lab-vehicle">
            <span className="size-2.5 rounded-full" style={{ background: teamColor(i) }} />{d.id} <span className="text-muted">{mode(i)}</span>
          </button>
        ))}
      </div>
      <p className="px-1 pt-1.5 text-[11.5px] text-muted">
        Drag to turn, scroll to zoom, click a vehicle&apos;s button to follow it. Thick line = already travelled · thin line = still to come.{" "}
        {cars ? "Grey dots = places where flying is allowed; orange ground = no flying above it. Trees, water, lamps, traffic lights and building styles are decoration." : scene.zones ? "Drones are drawn larger than life. Green = hubs · red blocks = no-fly zones, solid while closed, outlined while open · building windows are decoration." : "Drones are drawn larger than life. Red = closed at every height." + (scene.mission === "site" ? " Lanes are coloured once flown. Solar panels, tracks and the sea wall are decoration." : "")}
        {result?.observe ? " Camera sign = observation post; coloured ground = what that camera sees now; green = already observed." : ""}
        {result && !result.check.ok ? " Red bubble = too close." : ""}
      </p>
    </div>
  );
}
