"use client";

import dynamic from "next/dynamic";
import { Skeleton } from "@/components/ui";
import { cn, CATEGORY_COLORS, titleCase } from "@/lib/format";
import type { MapLayers } from "./types";

// Leaflet touches `window`, so the map renders client-side only.
export const OpsMap = dynamic(() => import("./OpsMapInner"), {
  ssr: false,
  loading: () => <Skeleton className="h-full min-h-[320px] w-full" />,
});

const LAYER_LABELS: [keyof MapLayers, string][] = [
  ["basemap", "Site picture (AI-generated)"],
  ["referenceTiles", "OSM reference tiles"],
  ["areas", "Monitored areas"],
  ["sectors", "Area sectors"],
  ["restricted", "Restricted zones"],
  ["assets", "Infrastructure POIs"],
  ["sources", "Cameras & sensors"],
  ["drones", "Drones"],
  ["photos", "Uploaded photos (GPS)"],
  ["events", "Events"],
  ["observations", "Observations"],
  ["weather", "Weather"],
  ["missionRoutes", "Mission routes"],
];

export function LayerControls({ layers, onChange }: { layers: MapLayers; onChange: (l: MapLayers) => void }) {
  return (
    <fieldset className="grid grid-cols-2 gap-x-3 gap-y-1 text-[12px]">
      <legend className="sr-only">Map layers</legend>
      {LAYER_LABELS.map(([k, label]) => (
        <label key={k} className="flex cursor-pointer items-center gap-1.5 text-muted hover:text-ink">
          <input type="checkbox" className="accent-[#22d3ee]" checked={layers[k]}
            onChange={(e) => onChange({ ...layers, [k]: e.target.checked })} />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

export function MapLegend({ className }: { className?: string }) {
  const cats = ["flooding", "fire_smoke", "thermal_anomaly", "blocked_access", "infrastructure_damage", "construction_change",
    "vegetation_terrain", "environmental_reading", "sensor_anomaly", "routine_inspection"];
  return (
    <div className={cn("space-y-2 text-[11px] text-muted", className)}>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1">
        {cats.map((c) => (
          <div key={c} className="flex items-center gap-1.5">
            <span className="inline-block size-2.5 rounded-full border border-black/40" style={{ background: CATEGORY_COLORS[c] }} />
            {titleCase(c)}
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-1 border-t border-line pt-2">
        <div className="flex items-center gap-1.5"><span className="inline-block size-2.5 rounded-full bg-ink" /> Solid dot = observed fact</div>
        <div className="flex items-center gap-1.5"><span className="inline-block size-2.5 rounded-full border border-dashed border-ink bg-ink/40" /> Faded/dashed = model interpretation or unverified report</div>
        <div className="flex items-center gap-1.5"><span className="inline-block size-3 rounded-full border-2 border-bad border-dashed" /> Ring = event (dashed red = conflicting)</div>
        <div className="flex items-center gap-1.5"><span className="inline-block h-3 w-4 bg-bad/30 ring-1 ring-bad" /> Restricted zone</div>
        <div className="flex items-center gap-1.5"><span className="inline-block size-3 rounded border border-sim" /> Drone (pink = simulated flight)</div>
      </div>
    </div>
  );
}
