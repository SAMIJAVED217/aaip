"""Database models.

Geospatial fields use PostGIS via GeoAlchemy2 (SRID 4326, WGS84). Every
tenant-owned table carries ``org_id`` and every query in the API layer filters
on it. String primary keys carry a readable prefix (``OBS-…``, ``EVT-…``) so
IDs can be cited in reports and assistant answers.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4).upper()}"


def _id_col(prefix: str):
    return mapped_column(String(32), primary_key=True, default=lambda: new_id(prefix))


def _org_fk():
    return mapped_column(String(32), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


# --------------------------------------------------------------------------- tenancy & access


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = _id_col("ORG")
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", String(32), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_code", String(64), ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True),
)


class Permission(Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(300))


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. "admin"
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(300), default="")
    permissions: Mapped[list[Permission]] = relationship(secondary=role_permissions, lazy="selectin")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id_col("USR")
    org_id: Mapped[str] = _org_fk()
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role_id: Mapped[str] = mapped_column(String(32), ForeignKey("roles.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    role: Mapped[Role] = relationship(lazy="joined")
    organization: Mapped[Organization] = relationship(lazy="joined")

    @property
    def permission_codes(self) -> set[str]:
        return {p.code for p in self.role.permissions}


# --------------------------------------------------------------------------- geography & sources


class MonitoredArea(Base):
    __tablename__ = "monitored_areas"
    id: Mapped[str] = _id_col("AREA")
    org_id: Mapped[str] = _org_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(20), default="monitored")  # monitored | restricted
    boundary = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True))
    # sectors: list of {id, name, polygon(GeoJSON)}; assets: list of {id, name, type, lat, lon}
    sectors: Mapped[list] = mapped_column(JSON, default=list)
    assets: Mapped[list] = mapped_column(JSON, default=list)
    launch_point: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {lat, lon}
    observation_schedule_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_fictional: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[str] = _id_col("SRC")
    org_id: Mapped[str] = _org_fk()
    name: Mapped[str] = mapped_column(String(200))
    source_type: Mapped[str] = mapped_column(String(40), index=True)
    adapter: Mapped[str] = mapped_column(String(60))  # adapter registry key
    config_status: Mapped[str] = mapped_column(String(30), default="configured")  # configured|not_configured|disabled
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_interval_s: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = static dataset
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reliability: Mapped[dict] = mapped_column(JSON, default=dict)  # {score, basis, notes}
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    location = mapped_column(Geometry("POINT", srid=4326, spatial_index=True), nullable=True)
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TelemetryReading(Base):
    """Raw time-series readings (drone telemetry, weather, sensors, forecasts)."""

    __tablename__ = "telemetry_readings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = _org_fk()
    data_source_id: Mapped[str] = mapped_column(String(32), ForeignKey("data_sources.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))  # drone_position|weather|tide|soil|sensor|forecast|camera_frame
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    location = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        Index("ix_telemetry_source_time", "data_source_id", "recorded_at"),
        Index("ix_telemetry_org_kind_time", "org_id", "kind", "recorded_at"),
    )


class AircraftProfile(Base):
    __tablename__ = "aircraft_profiles"
    id: Mapped[str] = _id_col("UAV")
    org_id: Mapped[str] = _org_fk()
    callsign: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    airframe: Mapped[str] = mapped_column(String(40))  # multirotor | fixed_wing | vtol
    role: Mapped[str] = mapped_column(String(60), default="visual")
    cruise_speed_mps: Mapped[float] = mapped_column(Float)
    max_flight_time_min: Mapped[float] = mapped_column(Float)
    battery_capacity_wh: Mapped[float] = mapped_column(Float)
    cruise_power_w: Mapped[float] = mapped_column(Float)
    hover_power_w: Mapped[float] = mapped_column(Float)
    climb_rate_mps: Mapped[float] = mapped_column(Float, default=3.0)
    max_wind_mps: Mapped[float] = mapped_column(Float)
    camera_hfov_deg: Mapped[float] = mapped_column(Float)
    default_altitude_m: Mapped[float] = mapped_column(Float, default=60)
    sensors: Mapped[list] = mapped_column(JSON, default=list)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    telemetry_source_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("data_sources.id"), nullable=True)
    dock_location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- observations & events


class EvidenceAsset(Base):
    __tablename__ = "evidence_assets"
    id: Mapped[str] = _id_col("IMG")
    org_id: Mapped[str] = _org_fk()
    kind: Mapped[str] = mapped_column(String(20), default="image")  # image | derived | document
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(400))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_source_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("data_sources.id"), nullable=True)
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    location = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    # geo: {north, south, east, west, gsd_m} when the image is geo-referenced
    geo: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # values read from the photo file itself (EXIF/XMP); see services/photo_meta.py
    capture_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


observation_assets = Table(
    "observation_assets",
    Base.metadata,
    Column("observation_id", String(32), ForeignKey("observations.id", ondelete="CASCADE"), primary_key=True),
    Column("asset_id", String(32), ForeignKey("evidence_assets.id", ondelete="CASCADE"), primary_key=True),
)


class Observation(Base):
    __tablename__ = "observations"
    id: Mapped[str] = _id_col("OBS")
    org_id: Mapped[str] = _org_fk()
    data_source_id: Mapped[str] = mapped_column(String(32), ForeignKey("data_sources.id"), index=True)
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True, index=True)
    event_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("events.id"), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    location = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # observed_fact | model_interpretation | unverified_report
    information_class: Mapped[str] = mapped_column(String(30), default="unverified_report")
    assertion: Mapped[str] = mapped_column(String(10), default="present")  # present | absent | unknown
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_method: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="New", index=True)
    analyst_notes: Mapped[str] = mapped_column(Text, default="")
    duplicate_of_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("observations.id"), nullable=True)
    duplicate_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    measurements: Mapped[dict] = mapped_column(JSON, default=dict)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)

    assets: Mapped[list[EvidenceAsset]] = relationship(secondary=observation_assets, lazy="selectin")


class EventObservation(Base):
    __tablename__ = "event_observations"
    event_id: Mapped[str] = mapped_column(String(32), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    observation_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("observations.id", ondelete="CASCADE"), primary_key=True
    )
    relation: Mapped[str] = mapped_column(String(20), default="supporting")  # supporting | contradicting
    note: Mapped[str] = mapped_column(String(400), default="")


class EventLink(Base):
    __tablename__ = "event_links"
    event_id: Mapped[str] = mapped_column(String(32), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    related_event_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(String(300), default="")


class Event(Base):
    __tablename__ = "events"
    id: Mapped[str] = _id_col("EVT")
    org_id: Mapped[str] = _org_fk()
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    location = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    first_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="New", index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    analyst_notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# --------------------------------------------------------------------------- missions


class Mission(Base):
    __tablename__ = "missions"
    id: Mapped[str] = _id_col("MSN")
    org_id: Mapped[str] = _org_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    objective_type: Mapped[str] = mapped_column(
        String(40)
    )  # infrastructure_inspection | environmental_monitoring | ...
    objective: Mapped[str] = mapped_column(Text)
    area_id: Mapped[str] = mapped_column(String(32), ForeignKey("monitored_areas.id"))
    custom_aoi = mapped_column(Geometry("POLYGON", srid=4326), nullable=True)
    planned_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_source_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("data_sources.id"), nullable=True)
    aircraft_id: Mapped[str] = mapped_column(String(32), ForeignKey("aircraft_profiles.id"))
    required_coverage_pct: Mapped[float] = mapped_column(Float, default=90.0)
    status: Mapped[str] = mapped_column(String(30), default="Draft", index=True)
    created_by: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"))
    reviewer_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_route_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    checklist: Mapped[dict] = mapped_column(JSON, default=dict)
    simulation: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    report_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    constraints: Mapped[list[MissionConstraint]] = relationship(
        back_populates="mission", cascade="all, delete-orphan", lazy="selectin"
    )
    routes: Mapped[list[MissionRoute]] = relationship(
        back_populates="mission", cascade="all, delete-orphan", lazy="selectin", order_by="MissionRoute.created_at"
    )


class MissionConstraint(Base):
    __tablename__ = "mission_constraints"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mission_id: Mapped[str] = mapped_column(String(32), ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), default="")
    note: Mapped[str] = mapped_column(String(300), default="")
    mission: Mapped[Mission] = relationship(back_populates="constraints")

    __table_args__ = (UniqueConstraint("mission_id", "kind", name="uq_mission_constraint_kind"),)


class MissionRoute(Base):
    __tablename__ = "mission_routes"
    id: Mapped[str] = _id_col("RTE")
    mission_id: Mapped[str] = mapped_column(String(32), ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    pattern: Mapped[str] = mapped_column(String(40))
    path = mapped_column(Geometry("MULTILINESTRING", srid=4326))
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    assumptions: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    feasible: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    mission: Mapped[Mission] = relationship(back_populates="routes")


# --------------------------------------------------------------------------- analysis


class ImageComparison(Base):
    __tablename__ = "image_comparisons"
    id: Mapped[str] = _id_col("CMP")
    org_id: Mapped[str] = _org_fk()
    title: Mapped[str] = mapped_column(String(200))
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    before_asset_id: Mapped[str] = mapped_column(String(32), ForeignKey("evidence_assets.id"))
    after_asset_id: Mapped[str] = mapped_column(String(32), ForeignKey("evidence_assets.id"))
    method: Mapped[str] = mapped_column(String(60), default="opencv_lab_absdiff_v1")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | completed | failed
    heatmap_asset_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("evidence_assets.id"), nullable=True)
    overlay_asset_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("evidence_assets.id"), nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    limitations: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChangeFinding(Base):
    __tablename__ = "change_findings"
    id: Mapped[str] = _id_col("FND")
    org_id: Mapped[str] = _org_fk()
    comparison_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("image_comparisons.id", ondelete="CASCADE"), nullable=True, index=True
    )
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(40))  # current (possibly analyst-corrected) category
    title: Mapped[str] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(30))  # computed | analyst_annotation | illustrative_sample
    method: Mapped[str] = mapped_column(String(80))
    bbox: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # pixel coords {x, y, w, h} in "after" image
    location = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    change_magnitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    limitations: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(30), default="pending_review")
    original_result: Mapped[dict] = mapped_column(JSON, default=dict)  # immutable machine output
    linked_evidence: Mapped[list] = mapped_column(JSON, default=list)
    observation_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("observations.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RiskForecast(Base):
    __tablename__ = "risk_forecasts"
    id: Mapped[str] = _id_col("FCST")
    org_id: Mapped[str] = _org_fk()
    area_id: Mapped[str] = mapped_column(String(32), ForeignKey("monitored_areas.id"), index=True)
    risk_type: Mapped[str] = mapped_column(String(40))  # flood | fire_weather | infrastructure
    score: Mapped[float] = mapped_column(Float)
    category: Mapped[str] = mapped_column(String(20))
    band_low: Mapped[float] = mapped_column(Float)
    band_high: Mapped[float] = mapped_column(Float)
    band_method: Mapped[str] = mapped_column(String(300))
    horizon_hours: Mapped[int] = mapped_column(Integer)
    rule_version: Mapped[str] = mapped_column(String(40))
    inputs: Mapped[list] = mapped_column(JSON, default=list)
    missing_inputs: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[dict] = mapped_column(JSON, default=dict)
    recommended_steps: Mapped[list] = mapped_column(JSON, default=list)
    limitations: Mapped[list] = mapped_column(JSON, default=list)
    review_status: Mapped[str] = mapped_column(String(20), default="unreviewed")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = _id_col("ALR")
    org_id: Mapped[str] = _org_fk()
    alert_type: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str] = mapped_column(String(10))  # info | warning | critical
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="open", index=True
    )  # open|acknowledged|escalated|dismissed|resolved
    dedupe_key: Mapped[str] = mapped_column(String(200))
    notes: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("org_id", "dedupe_key", name="uq_alert_dedupe"),)


class AnalystReview(Base):
    __tablename__ = "analyst_reviews"
    id: Mapped[str] = _id_col("REV")
    org_id: Mapped[str] = _org_fk()
    target_type: Mapped[str] = mapped_column(String(30), index=True)  # finding | observation | event | forecast
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    reviewer_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(30))
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    from_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    to_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    linked_evidence: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- reports & audit


class IntelligenceReport(Base):
    __tablename__ = "intelligence_reports"
    id: Mapped[str] = _id_col("RPT")
    org_id: Mapped[str] = _org_fk()
    title: Mapped[str] = mapped_column(String(300))
    area_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("monitored_areas.id"), nullable=True)
    mission_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("missions.id"), nullable=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | final
    selection: Mapped[dict] = mapped_column(JSON, default=dict)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    analyst_conclusions: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"))
    finalized_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReportEvidence(Base):
    __tablename__ = "report_evidence"
    report_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("intelligence_reports.id", ondelete="CASCADE"), primary_key=True
    )
    entity_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    section: Mapped[str] = mapped_column(String(60))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = _org_fk()
    actor_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(200), default="system")
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(40), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(String(500))
    changes: Mapped[dict] = mapped_column(JSON, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class FeedbackItem(Base):
    __tablename__ = "feedback_items"
    id: Mapped[str] = _id_col("FDB")
    org_id: Mapped[str] = _org_fk()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"))
    page: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(30))  # bug | feature_request | usability | data_quality | other
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="new")  # new | triaged | planned | closed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
