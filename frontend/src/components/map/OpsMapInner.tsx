"use client";

import L from "leaflet";
import { useEffect, useMemo } from "react";
import {
  Circle,
  CircleMarker,
  ImageOverlay,
  MapContainer,
  Marker,
  Polygon,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
} from "react-leaflet";
import { ago, CATEGORY_COLORS, fmtTime, titleCase } from "@/lib/format";
import type { MapConfig, MapData, MapLayers, Selection } from "./types";

type LatLngTuple = [number, number];
const ring = (coords: number[][]): LatLngTuple[] => coords.map(([lon, lat]) => [lat, lon]);

const STATUS_COLOR: Record<string, string> = {
  Conflicting: "#f0605d", Verified: "#34d399", New: "#22d3ee", "Under Review": "#93c5fd", Dismissed: "#5d7491",
};
const HEALTH_COLOR: Record<string, string> = {
  online: "#34d399", delayed: "#f5b544", stale: "#f0605d", offline: "#f0605d", unavailable: "#5d7491", static: "#93c5fd",
  on_demand: "#93c5fd",
};

function FitTo({ bounds, focus }: { bounds?: L.LatLngBoundsExpression; focus?: string }) {
  const map = useMap();
  useEffect(() => {
    if (!bounds) return;
    // the container may still be resizing (dynamic import, flex layout) — measure first, then fit
    const fit = () => {
      map.invalidateSize();
      map.fitBounds(bounds, { padding: [12, 12], maxZoom: 19 });
    };
    fit();
    const t = setTimeout(fit, 150);
    const ro = new ResizeObserver(() => map.invalidateSize());
    ro.observe(map.getContainer());
    return () => {
      clearTimeout(t);
      ro.disconnect();
    };
  }, [map, bounds, focus]);
  return null;
}

function sourceIcon(type: string, status: string, selected: boolean) {
  const c = HEALTH_COLOR[status] ?? "#93c5fd";
  const glyph = type === "fixed_camera" ? "◉" : type === "weather" ? "☁" : type === "environmental_sensor" ? "≈" : "•";
  return L.divIcon({
    className: "",
    html: `<div class="map-icon${selected ? " selected" : ""}" style="width:20px;height:20px;background:${c}">${glyph}</div>`,
    iconSize: [20, 20],
    iconAnchor: [10, 10],
  });
}

const plain = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function vehicleIcon(name: string, color: string) {
  return L.divIcon({
    className: "",
    html: `<div class="drone-icon" style="border-color:${color};color:${color}">${plain(name.replace(/^.*-(?=.)/, ""))}</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

function droneIcon(callsign: string, flying: boolean) {
  return L.divIcon({
    className: "",
    html: `<div class="drone-icon${flying ? " flying" : ""}">${plain(callsign.replace("UAV-", ""))}</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

export default function OpsMapInner({
  config, data, layers, selected, onSelect, height = 520, focusPolygon, routes, gaps, simPosition, vehicles, dots, dotColor, className,
}: {
  config: MapConfig;
  data?: MapData;
  layers: MapLayers;
  selected?: Selection | null;
  onSelect?: (s: Selection) => void;
  height?: number | string;
  focusPolygon?: number[][];
  routes?: { id: string; coords: number[][][]; color: string; dashed?: boolean; label?: string; weight?: number }[];
  gaps?: number[][][][];
  simPosition?: { lat: number; lon: number; label?: string } | null;
  /** Simulated drones of one team, each in its own colour. */
  vehicles?: { id: string; lat: number; lon: number; color: string; note?: string }[];
  dots?: { lat: number; lon: number }[];
  dotColor?: string;
  className?: string;
}) {
  const b = config.basemap_bounds;
  const imageBounds = useMemo<L.LatLngBoundsExpression | undefined>(
    () => (b ? [[b.south, b.west], [b.north, b.east]] : undefined), [b]);
  // Without a basemap, open on the monitored areas. A string key keeps the view still when data refreshes.
  const areaPoints = b ? [] : (data?.areas ?? []).flatMap((a) => a.boundary.coordinates[0]);
  const areaKey = areaPoints.length ? JSON.stringify([
    [Math.min(...areaPoints.map((c) => c[1])), Math.min(...areaPoints.map((c) => c[0]))],
    [Math.max(...areaPoints.map((c) => c[1])), Math.max(...areaPoints.map((c) => c[0]))],
  ]) : "";
  const fitBounds = useMemo<L.LatLngBoundsExpression | undefined>(() => {
    if (focusPolygon?.length) {
      const lats = focusPolygon.map((c) => c[1]);
      const lons = focusPolygon.map((c) => c[0]);
      return [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]];
    }
    return imageBounds ?? (areaKey ? JSON.parse(areaKey) : undefined);
  }, [focusPolygon, imageBounds, areaKey]);
  const center: LatLngTuple = config.center ? [config.center.lat, config.center.lon] : [30, -140];
  const isSel = (type: string, id: string) => selected?.type === type && selected.id === id;

  return (
    <div className={className} style={{ height }} data-testid="ops-map">
      <MapContainer center={center} zoom={config.default_zoom ?? 15} minZoom={12} maxZoom={19} zoomSnap={0.25}
        style={{ height: "100%", width: "100%", borderRadius: 8 }} attributionControl>
        {layers.referenceTiles && (
          <TileLayer url={config.reference_tiles.url} attribution={config.reference_tiles.attribution} maxZoom={19} />
        )}
        {layers.basemap && config.basemap_url && imageBounds && (
          <ImageOverlay url={config.basemap_url} bounds={imageBounds} opacity={layers.referenceTiles ? 0.85 : 1}
            attribution="AI-generated demo picture (fictional facility)" />
        )}
        <FitTo bounds={fitBounds} focus={JSON.stringify(focusPolygon?.[0] ?? null)} />

        {layers.areas && data?.areas.map((a) => (
          <Polygon key={a.id} positions={ring(a.boundary.coordinates[0])}
            pathOptions={{ color: isSel("area", a.id) ? "#67e8f9" : "#22d3ee", weight: isSel("area", a.id) ? 3 : 1.6,
              fillOpacity: 0.05, dashArray: "6 4" }}
            eventHandlers={{ click: () => onSelect?.({ type: "area", id: a.id }) }}>
            <Tooltip sticky>{a.name}</Tooltip>
          </Polygon>
        ))}
        {layers.sectors && data?.areas.flatMap((a) => a.sectors.map((s) => (
          <Polygon key={`${a.id}-${s.id}`} positions={ring(s.polygon.coordinates[0])}
            pathOptions={{ color: "#5d7491", weight: 0.8, fillOpacity: 0, dashArray: "2 4" }}>
            <Tooltip sticky>{a.name.split("—")[0]}· {s.name}</Tooltip>
          </Polygon>
        )))}
        {layers.restricted && data?.restricted.map((r) => (
          <Polygon key={r.id} positions={ring(r.boundary.coordinates[0])}
            pathOptions={{ color: "#f0605d", weight: 1.5, fillColor: "#f0605d", fillOpacity: 0.18 }}>
            <Tooltip sticky>{r.name}</Tooltip>
          </Polygon>
        ))}
        {gaps?.map((poly, i) => (
          <Polygon key={`gap-${i}`} positions={ring(poly[0])}
            pathOptions={{ color: "#f5b544", weight: 1, fillColor: "#f5b544", fillOpacity: 0.35 }}>
            <Tooltip sticky>Coverage gap (simulated plan)</Tooltip>
          </Polygon>
        ))}
        {routes?.map((r) => r.coords.map((line, i) => (
          <Polyline key={`${r.id}-${i}`} positions={ring(line)}
            pathOptions={{ color: r.color, weight: r.weight ?? 2.2, dashArray: r.dashed ? "5 5" : undefined, opacity: 0.95 }}>
            {r.label && <Tooltip sticky>{r.label}</Tooltip>}
          </Polyline>
        )))}
        {layers.missionRoutes && data?.mission_routes?.map((m) => m.route.path.coordinates.map((line, i) => (
          <Polyline key={`${m.mission_id}-${i}`} positions={ring(line)}
            pathOptions={{ color: m.status === "Simulated In Progress" ? "#f472b6" : "#a78bfa", weight: 1.6, dashArray: "4 4", opacity: 0.8 }}>
            <Tooltip sticky>{m.mission_id} · {m.name} ({m.status}) — simulated plan</Tooltip>
          </Polyline>
        )))}
        {layers.assets && data?.assets.map((a) => (
          <CircleMarker key={a.id} center={[a.lat, a.lon]} radius={3.5}
            pathOptions={{ color: "#dbe6f2", weight: 1, fillColor: "#0b1829", fillOpacity: 1 }}>
            <Tooltip direction="top">{a.name}</Tooltip>
          </CircleMarker>
        ))}
        {layers.sources && data?.sources.map((s) => s.location && (
          <Marker key={s.id} position={[s.location.lat, s.location.lon]} icon={sourceIcon(s.source_type, s.health.status, isSel("source", s.id))}
            eventHandlers={{ click: () => onSelect?.({ type: "source", id: s.id }) }}>
            <Tooltip direction="top">{s.name} — {titleCase(s.health.status)}</Tooltip>
          </Marker>
        ))}
        {layers.weather && data?.weather?.location && (
          <Circle center={[data.weather.location.lat, data.weather.location.lon]} radius={260}
            pathOptions={{ color: "#93c5fd", weight: 1, fillOpacity: 0.06, dashArray: "3 6" }}>
            <Tooltip sticky>
              {data.weather.simulated ? "SAMPLE weather (synthetic)" : "Weather"}: wind {String(data.weather.wind_mps ?? "—")} m/s from {String(data.weather.wind_from_deg ?? "—")}°,
              {" "}{String(data.weather.temp_c ?? "—")} °C, RH {String(data.weather.rh_pct ?? "—")} % · {ago(data.weather.recorded_at)}
            </Tooltip>
          </Circle>
        )}
        {layers.events && data?.events.map((e) => e.location && (
          <CircleMarker key={e.id} center={[e.location.lat, e.location.lon]} radius={isSel("event", e.id) ? 15 : 12}
            pathOptions={{ color: STATUS_COLOR[e.status] ?? "#22d3ee", weight: isSel("event", e.id) ? 3.5 : 2, fillOpacity: 0.08,
              dashArray: e.status === "Conflicting" ? "3 3" : undefined }}
            className={`event-marker event-${e.id}`}
            eventHandlers={{ click: () => onSelect?.({ type: "event", id: e.id }) }}>
            <Tooltip direction="top">{e.id} · {e.title} ({e.status})</Tooltip>
          </CircleMarker>
        ))}
        {layers.observations && data?.observations.map((o) => o.location && (
          <CircleMarker key={o.id} center={[o.location.lat, o.location.lon]} radius={isSel("observation", o.id) ? 8 : 5.5}
            pathOptions={{ color: isSel("observation", o.id) ? "#ffffff" : "#06121f", weight: isSel("observation", o.id) ? 2.5 : 1.2,
              fillColor: CATEGORY_COLORS[o.category] ?? "#cbd5e1", fillOpacity: o.information_class === "observed_fact" ? 1 : 0.55,
              dashArray: o.information_class === "observed_fact" ? undefined : "2 2" }}
            className={`obs-marker obs-${o.id}`}
            eventHandlers={{ click: () => onSelect?.({ type: "observation", id: o.id }) }}>
            <Popup>
              <div className="space-y-0.5">
                <div className="mono text-[11px] text-accent">{o.id}</div>
                <div className="font-semibold">{o.title}</div>
                <div>{fmtTime(o.observed_at)} · {o.source_name}</div>
                <div>{o.information_class_label} · {o.status}{o.simulated ? " · SIMULATED" : ""}</div>
                <div>Confidence: {o.confidence !== null ? `${Math.round(o.confidence * 100)}% (${o.confidence_method})` : "not provided"}</div>
              </div>
            </Popup>
          </CircleMarker>
        ))}
        {layers.photos && data?.photos.map((p) => (
          <CircleMarker key={p.id} center={[p.location.lat, p.location.lon]} radius={6} className={`photo-marker photo-${p.id}`}
            pathOptions={{ color: "#ffffff", weight: 2, fillColor: "#2563eb", fillOpacity: 1 }}>
            <Popup>
              <img src={p.thumb_url} alt={p.title} style={{ width: 180 }} />
              <div className="font-semibold">{p.title}</div>
              <div>{p.captured_at ? fmtTime(p.captured_at) : "Capture time unknown"}</div>
            </Popup>
          </CircleMarker>
        ))}
        {layers.drones && data?.drones.map((d) => d.position && (
          <Marker key={d.callsign} position={[d.position.lat, d.position.lon]}
            icon={droneIcon(d.callsign, String(d.state).startsWith("simulated_mission"))} zIndexOffset={500}
            eventHandlers={{ click: () => onSelect?.({ type: "drone", id: d.callsign }) }}>
            <Tooltip direction="top">
              {d.callsign} — {titleCase(String(d.state))} · battery {d.battery_pct ?? "—"}% · {d.simulated ? "SIMULATED" : "real"} telemetry {ago(d.recorded_at)}
            </Tooltip>
          </Marker>
        ))}
        {dots?.map((p, i) => (
          <CircleMarker key={`dot-${i}`} center={[p.lat, p.lon]} radius={2} interactive={false}
            pathOptions={{ stroke: false, fillColor: dotColor ?? "#8da3bc", fillOpacity: 0.6 }} />
        ))}
        {vehicles?.map((v) => (
          <Marker key={v.id} position={[v.lat, v.lon]} icon={vehicleIcon(v.id, v.color)} zIndexOffset={800}>
            <Tooltip direction="top">{v.id} (simulated){v.note ? ` · ${v.note}` : ""}</Tooltip>
          </Marker>
        ))}
        {simPosition && (
          <Marker position={[simPosition.lat, simPosition.lon]} icon={droneIcon(simPosition.label ?? "SIM", true)} zIndexOffset={800}>
            <Tooltip permanent direction="top">SIMULATED position</Tooltip>
          </Marker>
        )}
      </MapContainer>
    </div>
  );
}
