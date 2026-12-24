export type LatLon = { lat: number; lon: number };
export type GeoPolygon = { type: "Polygon"; coordinates: number[][][] };
export type GeoMultiLine = { type: "MultiLineString"; coordinates: number[][][] };
export type GeoMultiPolygon = { type: "MultiPolygon"; coordinates: number[][][][] };

export type Health = {
  status: "online" | "delayed" | "stale" | "offline" | "unavailable" | "static" | "on_demand";
  reason: string;
  age_seconds: number | null;
  last_success_at: string | null;
  is_simulated: boolean;
};

export type Me = {
  user: { id: string; email: string; full_name: string; role_id: string; role: string };
  permissions: string[];
  organization: { id: string; name: string; is_demo: boolean };
  app: { name: string; short_name: string; version: string; environment: string; simulator_enabled: boolean; llm_provider: string };
};

export type Area = {
  id: string;
  name: string;
  description: string;
  kind: "monitored" | "restricted";
  boundary: GeoPolygon;
  sectors: { id: string; name: string; polygon: GeoPolygon }[];
  assets: { id: string; name: string; type: string; lat: number; lon: number }[];
  launch_point: LatLon | null;
  observation_schedule_hours: number | null;
  is_fictional: boolean;
};

export type Source = {
  id: string;
  name: string;
  source_type: string;
  source_type_label: string;
  adapter: string;
  adapter_label: string;
  adapter_mode: string | null;
  adapter_description: string | null;
  config_status: string;
  expected_interval_s: number | null;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  reliability: { score?: number | null; basis?: string; notes?: string };
  is_simulated: boolean;
  location: LatLon | null;
  area_id: string | null;
  health: Health;
  observation_count?: number;
  reading_count?: number;
};

export type Observation = {
  id: string;
  data_source_id: string;
  source_name: string | null;
  source_type: string | null;
  area_id: string | null;
  event_id: string | null;
  category: string;
  category_label: string;
  title: string;
  description: string;
  location: LatLon | null;
  observed_at: string;
  ingested_at: string;
  information_class: "observed_fact" | "model_interpretation" | "unverified_report";
  information_class_label: string;
  assertion: "present" | "absent" | "unknown";
  confidence: number | null;
  confidence_method: string | null;
  status: string;
  analyst_notes: string;
  duplicate_of_id: string | null;
  duplicate_score: number | null;
  measurements: Record<string, number | string>;
  is_simulated: boolean;
  asset_ids: string[];
  temporal_class: "live" | "delayed" | "historical";
  ingest_lag_s: number;
  simulated: boolean;
};

export type EventRec = {
  id: string;
  area_id: string | null;
  category: string;
  category_label: string;
  title: string;
  description: string;
  location: LatLon | null;
  first_observed_at: string | null;
  last_observed_at: string | null;
  status: string;
  confidence: number | null;
  analyst_notes: string;
  updated_at: string;
  supporting_count?: number;
  contradicting_count?: number;
};

export type Alert = {
  id: string;
  alert_type: string;
  severity: "info" | "warning" | "critical";
  title: string;
  reason: string;
  entity_type: string | null;
  entity_id: string | null;
  area_id: string | null;
  status: string;
  notes: { at: string; by: string; action?: string; text: string }[];
  created_at: string;
  updated_at: string;
};

export type Asset = {
  id: string;
  kind: string;
  title: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  width: number | null;
  height: number | null;
  captured_at: string | null;
  data_source_id: string | null;
  area_id: string | null;
  location: LatLon | null;
  geo: { north: number; south: number; east: number; west: number; gsd_m?: number } | null;
  capture_meta: {
    altitude_m?: number; relative_altitude_m?: number; camera_make?: string; camera_model?: string; local_time?: string;
    gimbal_pitch_deg?: number; used_from_file?: string[];
  } | null;
  tags: string[];
  is_synthetic: boolean;
  url: string;
  thumb_url: string;
  created_at: string;
};

export type TeamPlan = {
  drones: {
    aircraft_id: string; callsign: string; lanes: [number, number][][]; distance_m: number; airborne_min: number; finish_min: number;
    battery_used_pct: number; path: [number, number, number, number][];
  }[];
  duration_s: number;
  sep_h_m: number;
  sep_v_m: number;
  buffer_s: number;
  min_separation_m: number | null;
  orders_tried: number;
  states: number;
};

export type RouteMetrics = {
  distance_m?: number;
  error?: string;
  duration_min: number;
  duration_range_min: [number, number] | null;
  battery_used_pct: number;
  battery_range_pct: [number, number] | null;
  battery_remaining_pct: number;
  energy_wh: number;
  reserve_required_pct: number;
  reserve_ok: boolean;
  max_flight_min: number;
  coverage_pct: number;
  required_coverage_pct: number;
  coverage_ok: boolean;
  gap_count: number;
  gap_area_m2: number;
  gaps_geojson: GeoMultiPolygon;
  survey_lanes: number;
  lane_spacing_m: number;
  swath_m: number;
  altitude_m: number;
  turns: number;
  min_groundspeed_mps: number;
  max_crosswind_mps: number;
  restricted_intrusions: { zone: string; length_m: number }[];
  checks: Record<string, boolean>;
  recommendation_reason?: string;
  per_aircraft?: { lanes: number; duration_min: number; battery_used_pct: number }[];
  team?: TeamPlan;
};

export type Route = {
  id: string;
  name: string;
  pattern: string;
  path: GeoMultiLine;
  metrics: RouteMetrics;
  assumptions: string[];
  warnings: string[];
  feasible: boolean;
  recommended: boolean;
};

export type Simulation = {
  active: boolean;
  progress: number;
  position?: LatLon;
  battery_pct?: number;
  elapsed_sim_min?: number;
  planned_min?: number;
  speedup?: number;
  drones?: { aircraft_id: string; callsign: string; position: LatLon; alt_m: number; battery_pct: number; finished: boolean }[];
  finished?: boolean;
  label?: string;
};

export type Checklist = {
  banner: string;
  generated_at?: string;
  edited_at?: string;
  edited_by?: string;
  sections: { key: string; title: string; items: { text: string; checked: boolean; ref?: string | null }[] }[];
};

export type Mission = {
  id: string;
  name: string;
  description: string;
  objective_type: string;
  objective: string;
  area_id: string;
  planned_start: string;
  aircraft_id: string;
  required_coverage_pct: number;
  status: string;
  created_by: string;
  reviewer_id: string | null;
  approved_by: string | null;
  approved_at: string | null;
  review_note: string | null;
  selected_route_id: string | null;
  report_id: string | null;
  created_at: string;
  constraints: Record<string, number>;
  selected_route_metrics?: RouteMetrics | null;
  simulation?: Simulation;
};

export type MissionDetail = Mission & {
  routes: Route[];
  checklist: Checklist;
  summary: Record<string, unknown>;
  area: Area;
  aircraft: Aircraft;
  simulation: Simulation;
  weather_used: Record<string, unknown>;
  names: { created_by?: string; reviewer?: string; approved_by?: string };
  available_actions: { action: string; to_status: string; allowed: boolean; reason: string | null }[];
  history: { action: string; summary: string; actor: string; at: string; changes: Record<string, unknown> }[];
  disclaimer: string;
};

export type Aircraft = {
  id: string;
  callsign: string;
  name: string;
  airframe: string;
  role: string;
  cruise_speed_mps: number;
  max_flight_time_min: number;
  battery_capacity_wh: number;
  cruise_power_w: number;
  hover_power_w: number;
  climb_rate_mps: number;
  max_wind_mps: number;
  camera_hfov_deg: number;
  default_altitude_m: number;
  sensors: string[];
  is_synthetic: boolean;
  telemetry_source_id: string | null;
  dock_location: LatLon | null;
};

export type Finding = {
  id: string;
  comparison_id: string | null;
  area_id: string | null;
  category: string;
  category_label: string;
  machine_category: string | null;
  title: string;
  origin: "computed" | "analyst_annotation" | "illustrative_sample";
  method: string;
  bbox: { x: number; y: number; w: number; h: number } | null;
  location: LatLon | null;
  area_m2: number | null;
  change_magnitude: number | null;
  confidence: number | null;
  limitations: string[];
  status: string;
  original_result: Record<string, unknown>;
  linked_evidence: string[];
  observation_id: string | null;
  created_at: string;
  reviews?: Review[];
};

export type Review = {
  decision: string;
  from_status: string | null;
  to_status: string | null;
  from_category: string | null;
  to_category: string | null;
  reason: string;
  reviewer: string;
  at: string;
};

export type Comparison = {
  id: string;
  title: string;
  area_id: string | null;
  before_asset_id: string;
  after_asset_id: string;
  method: string;
  params: Record<string, unknown>;
  status: string;
  heatmap_asset_id: string | null;
  overlay_asset_id: string | null;
  stats: {
    changed_pixel_pct: number;
    region_count: number;
    alignment: { applied: boolean; dx_px?: number; dy_px?: number; ecc_correlation?: number; reason?: string };
    normalisation: Record<string, { mean_shift: number; std_ratio: number }>;
    before_captured_at?: string;
    after_captured_at?: string;
    notes?: string[];
  };
  limitations: string[];
  created_at: string;
  finding_count?: number;
  pending_count?: number;
};

export type ForecastInput = {
  key: string;
  label: string;
  unit: string;
  weight: number;
  rule: string;
  value: number | null;
  sub_score: number | null;
  contribution?: number;
  freshness: "fresh" | "stale" | "missing";
  age_hours?: number;
  observed_at: string | null;
  source: string | null;
  evidence: string[];
  note?: string;
};

export type Forecast = {
  id: string;
  area_id: string;
  risk_type: string;
  score: number;
  category: string;
  band_low: number;
  band_high: number;
  band_method: string;
  horizon_hours: number;
  rule_version: string;
  inputs: ForecastInput[];
  missing_inputs: { key: string; label: string; weight: number }[];
  evidence: string[];
  explanation: { historical: string[]; current: string[]; projected: string[] };
  recommended_steps: string[];
  limitations: string[];
  review_status: string;
  generated_at: string;
  history?: { at: string; score: number; band_low: number; band_high: number }[];
};

export type Report = {
  id: string;
  title: string;
  area_id: string | null;
  mission_id: string | null;
  period_start: string;
  period_end: string;
  status: "draft" | "final";
  created_at: string;
  finalized_at: string | null;
  analyst_conclusions: string;
  created_by_name?: string;
  evidence_count?: number;
  content?: Record<string, unknown>;
};

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
