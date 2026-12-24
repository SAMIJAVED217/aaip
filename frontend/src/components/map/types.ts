import type { Area, EventRec, Health, LatLon, Observation, Route } from "@/lib/types";

export type MapConfig = {
  basemap_url: string | null;
  basemap_bounds: { north: number; south: number; east: number; west: number } | null;
  center: LatLon | null;
  default_zoom: number;
  show_reference_tiles: boolean;
  reference_tiles: { url: string; attribution: string };
  note: string;
};

export type MapData = {
  window: { start: string; end: string };
  areas: Area[];
  restricted: Area[];
  assets: { id: string; name: string; type: string; lat: number; lon: number; area_id: string }[];
  sources: { id: string; name: string; source_type: string; location: LatLon | null; health: Health; is_simulated: boolean }[];
  drones: { callsign: string; state: string; battery_pct: number; position: LatLon | null; recorded_at: string; mission_id?: string; progress?: number; simulated: boolean }[];
  photos: { id: string; title: string; captured_at: string | null; location: LatLon; thumb_url: string }[];
  observations: Observation[];
  events: EventRec[];
  weather: (Record<string, unknown> & { location: LatLon | null; recorded_at: string }) | null;
  mission_routes: { mission_id: string; name: string; status: string; route: Route }[];
};

export type MapLayers = {
  referenceTiles: boolean;
  basemap: boolean;
  areas: boolean;
  sectors: boolean;
  restricted: boolean;
  assets: boolean;
  sources: boolean;
  drones: boolean;
  photos: boolean;
  observations: boolean;
  events: boolean;
  weather: boolean;
  missionRoutes: boolean;
};

export type Selection = { type: "observation" | "event" | "source" | "drone" | "area"; id: string };

export const DEFAULT_LAYERS: MapLayers = {
  referenceTiles: false,
  basemap: true,
  areas: true,
  sectors: false,
  restricted: true,
  assets: true,
  sources: true,
  drones: true,
  photos: true,
  observations: true,
  events: true,
  weather: true,
  missionRoutes: true,
};
