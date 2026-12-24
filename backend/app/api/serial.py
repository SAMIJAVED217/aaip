"""Model -> JSON serialisers (one place, consistent field names)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain import CHANGE_CATEGORIES, INFORMATION_CLASSES, OBSERVATION_CATEGORIES, SOURCE_TYPES
from app.models import (
    AircraftProfile,
    Alert,
    ChangeFinding,
    DataSource,
    Event,
    EvidenceAsset,
    ImageComparison,
    IntelligenceReport,
    Mission,
    MissionRoute,
    MonitoredArea,
    Observation,
    RiskForecast,
    User,
)
from app.services.adapters import REGISTRY
from app.services.freshness import observation_temporal_class, source_health
from app.services.geo import geojson, latlon


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def user(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "role_id": u.role_id,
        "role": u.role.name,
        "is_active": u.is_active,
        "last_login_at": iso(u.last_login_at),
        "created_at": iso(u.created_at),
    }


def area(a: MonitoredArea) -> dict:
    return {
        "id": a.id,
        "name": a.name,
        "description": a.description,
        "kind": a.kind,
        "boundary": geojson(a.boundary),
        "sectors": a.sectors or [],
        "assets": a.assets or [],
        "launch_point": a.launch_point,
        "observation_schedule_hours": a.observation_schedule_hours,
        "is_fictional": a.is_fictional,
    }


def source(s: DataSource, settings: dict, counts: dict | None = None) -> dict:
    ad = REGISTRY.get(s.adapter)
    return {
        "id": s.id,
        "name": s.name,
        "source_type": s.source_type,
        "source_type_label": SOURCE_TYPES.get(s.source_type, s.source_type),
        "adapter": s.adapter,
        "adapter_label": ad.info.label if ad else s.adapter,
        "adapter_mode": ad.info.mode if ad else None,
        "adapter_description": ad.info.description if ad else None,
        "config_status": s.config_status,
        "expected_interval_s": s.expected_interval_s,
        "last_success_at": iso(s.last_success_at),
        "last_attempt_at": iso(s.last_attempt_at),
        "last_error": s.last_error,
        "reliability": s.reliability,
        "is_simulated": s.is_simulated,
        "location": latlon(s.location),
        "area_id": s.area_id,
        "health": source_health(s, settings),
        **(counts or {}),
    }


def asset(a: EvidenceAsset) -> dict:
    return {
        "id": a.id,
        "kind": a.kind,
        "title": a.title,
        "filename": a.filename,
        "content_type": a.content_type,
        "size_bytes": a.size_bytes,
        "sha256": a.sha256,
        "width": a.width,
        "height": a.height,
        "captured_at": iso(a.captured_at),
        "data_source_id": a.data_source_id,
        "area_id": a.area_id,
        "location": latlon(a.location),
        "geo": a.geo,
        "capture_meta": a.capture_meta,
        "tags": a.tags,
        "is_synthetic": a.is_synthetic,
        "uploaded_by": a.uploaded_by,
        "created_at": iso(a.created_at),
        "url": f"/api/assets/{a.id}/file?v={a.sha256[:12]}",
        "thumb_url": f"/api/assets/{a.id}/thumb?v={a.sha256[:12]}",
    }


def observation(o: Observation, settings: dict, src: DataSource | None = None) -> dict:
    return {
        "id": o.id,
        "data_source_id": o.data_source_id,
        "source_name": src.name if src else None,
        "source_type": src.source_type if src else None,
        "area_id": o.area_id,
        "event_id": o.event_id,
        "category": o.category,
        "category_label": OBSERVATION_CATEGORIES.get(o.category, o.category),
        "title": o.title,
        "description": o.description,
        "location": latlon(o.location),
        "observed_at": iso(o.observed_at),
        "ingested_at": iso(o.ingested_at),
        "information_class": o.information_class,
        "information_class_label": INFORMATION_CLASSES.get(o.information_class, o.information_class),
        "assertion": o.assertion,
        "confidence": o.confidence,
        "confidence_method": o.confidence_method,
        "status": o.status,
        "analyst_notes": o.analyst_notes,
        "duplicate_of_id": o.duplicate_of_id,
        "duplicate_score": o.duplicate_score,
        "measurements": o.measurements,
        "is_simulated": o.is_simulated,
        "asset_ids": [a.id for a in o.assets],
        **observation_temporal_class(o, settings),
    }


def event(e: Event, counts: dict | None = None) -> dict:
    return {
        "id": e.id,
        "area_id": e.area_id,
        "category": e.category,
        "category_label": OBSERVATION_CATEGORIES.get(e.category, e.category),
        "title": e.title,
        "description": e.description,
        "location": latlon(e.location),
        "first_observed_at": iso(e.first_observed_at),
        "last_observed_at": iso(e.last_observed_at),
        "status": e.status,
        "confidence": e.confidence,
        "analyst_notes": e.analyst_notes,
        "updated_at": iso(e.updated_at),
        **(counts or {}),
    }


def alert(a: Alert) -> dict:
    return {
        "id": a.id,
        "alert_type": a.alert_type,
        "severity": a.severity,
        "title": a.title,
        "reason": a.reason,
        "entity_type": a.entity_type,
        "entity_id": a.entity_id,
        "area_id": a.area_id,
        "status": a.status,
        "notes": a.notes,
        "created_at": iso(a.created_at),
        "updated_at": iso(a.updated_at),
    }


def aircraft(a: AircraftProfile) -> dict:
    return {
        "id": a.id,
        "callsign": a.callsign,
        "name": a.name,
        "airframe": a.airframe,
        "role": a.role,
        "cruise_speed_mps": a.cruise_speed_mps,
        "max_flight_time_min": a.max_flight_time_min,
        "battery_capacity_wh": a.battery_capacity_wh,
        "cruise_power_w": a.cruise_power_w,
        "hover_power_w": a.hover_power_w,
        "climb_rate_mps": a.climb_rate_mps,
        "max_wind_mps": a.max_wind_mps,
        "camera_hfov_deg": a.camera_hfov_deg,
        "default_altitude_m": a.default_altitude_m,
        "sensors": a.sensors,
        "is_synthetic": a.is_synthetic,
        "telemetry_source_id": a.telemetry_source_id,
        "dock_location": a.dock_location,
    }


def route(r: MissionRoute) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "pattern": r.pattern,
        "path": geojson(r.path),
        "metrics": r.metrics,
        "assumptions": r.assumptions,
        "warnings": r.warnings,
        "feasible": r.feasible,
        "recommended": r.recommended,
        "created_at": iso(r.created_at),
    }


def mission(m: Mission, full: bool = False) -> dict:
    d = {
        "id": m.id,
        "name": m.name,
        "description": m.description,
        "objective_type": m.objective_type,
        "objective": m.objective,
        "area_id": m.area_id,
        "custom_aoi": geojson(m.custom_aoi),
        "planned_start": iso(m.planned_start),
        "data_source_id": m.data_source_id,
        "aircraft_id": m.aircraft_id,
        "required_coverage_pct": m.required_coverage_pct,
        "status": m.status,
        "created_by": m.created_by,
        "reviewer_id": m.reviewer_id,
        "approved_by": m.approved_by,
        "approved_at": iso(m.approved_at),
        "review_note": m.review_note,
        "selected_route_id": m.selected_route_id,
        "report_id": m.report_id,
        "created_at": iso(m.created_at),
        "updated_at": iso(m.updated_at),
        "constraints": {c.kind: c.value for c in m.constraints},
    }
    if full:
        d.update(
            {
                "routes": [route(r) for r in m.routes],
                "checklist": m.checklist,
                "summary": m.summary,
                "simulation_config": m.simulation,
            }
        )
    else:
        sel = next((r for r in m.routes if r.id == m.selected_route_id), None)
        # timed team paths are large and only needed on the mission's own page
        d["selected_route_metrics"] = {k: v for k, v in sel.metrics.items() if k != "team"} if sel else None
    return d


def comparison(c: ImageComparison) -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "area_id": c.area_id,
        "before_asset_id": c.before_asset_id,
        "after_asset_id": c.after_asset_id,
        "method": c.method,
        "params": c.params,
        "status": c.status,
        "heatmap_asset_id": c.heatmap_asset_id,
        "overlay_asset_id": c.overlay_asset_id,
        "stats": c.stats,
        "limitations": c.limitations,
        "error": c.error,
        "created_by": c.created_by,
        "created_at": iso(c.created_at),
    }


def finding(f: ChangeFinding) -> dict:
    return {
        "id": f.id,
        "comparison_id": f.comparison_id,
        "area_id": f.area_id,
        "category": f.category,
        "category_label": CHANGE_CATEGORIES.get(f.category, f.category),
        "machine_category": f.original_result.get("category") if f.origin == "computed" else None,
        "title": f.title,
        "origin": f.origin,
        "method": f.method,
        "bbox": f.bbox,
        "location": latlon(f.location),
        "area_m2": f.area_m2,
        "change_magnitude": f.change_magnitude,
        "confidence": f.confidence,
        "limitations": f.limitations,
        "status": f.status,
        "original_result": f.original_result,
        "linked_evidence": f.linked_evidence,
        "observation_id": f.observation_id,
        "created_by": f.created_by,
        "created_at": iso(f.created_at),
    }


def forecast(f: RiskForecast) -> dict:
    return {
        "id": f.id,
        "area_id": f.area_id,
        "risk_type": f.risk_type,
        "score": f.score,
        "category": f.category,
        "band_low": f.band_low,
        "band_high": f.band_high,
        "band_method": f.band_method,
        "horizon_hours": f.horizon_hours,
        "rule_version": f.rule_version,
        "inputs": f.inputs,
        "missing_inputs": f.missing_inputs,
        "evidence": f.evidence,
        "explanation": f.explanation,
        "recommended_steps": f.recommended_steps,
        "limitations": f.limitations,
        "review_status": f.review_status,
        "generated_at": iso(f.generated_at),
    }


def report(r: IntelligenceReport, full: bool = False) -> dict:
    d = {
        "id": r.id,
        "title": r.title,
        "area_id": r.area_id,
        "mission_id": r.mission_id,
        "period_start": iso(r.period_start),
        "period_end": iso(r.period_end),
        "status": r.status,
        "selection": r.selection,
        "created_by": r.created_by,
        "finalized_by": r.finalized_by,
        "created_at": iso(r.created_at),
        "finalized_at": iso(r.finalized_at),
        "analyst_conclusions": r.analyst_conclusions,
    }
    if full:
        d["content"] = r.content
    return d
