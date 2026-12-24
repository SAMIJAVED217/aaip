"""Request/response schemas (Pydantic). Server-side validation for every write."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.domain import CHANGE_CATEGORIES, INFORMATION_CLASSES, MISSION_OBJECTIVES, OBSERVATION_CATEGORIES

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Open(BaseModel):
    """Response model that documents key fields but allows additional ones."""

    model_config = ConfigDict(extra="allow")


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


# ------------------------------------------------------------------ auth & users


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(Open):
    id: str
    email: str
    full_name: str
    role_id: str
    is_active: bool


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    role_id: Literal["admin", "supervisor", "analyst", "operator", "viewer"]
    password: str = Field(min_length=12, max_length=200, description="Initial password (min 12 chars)")


class UserUpdate(BaseModel):
    role_id: Literal["admin", "supervisor", "analyst", "operator", "viewer"] | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=200)


# ------------------------------------------------------------------ geography


class GeoJSONPolygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[list[float]]]

    @field_validator("coordinates")
    @classmethod
    def _ring(cls, v):
        if not v or len(v[0]) < 4:
            raise ValueError("Polygon ring needs at least 4 positions (closed)")
        for lon, lat, *_ in v[0]:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError("Coordinates must be [lon, lat] in WGS84")
        return v


class AreaCreate(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=2000)
    kind: Literal["monitored", "restricted"] = "monitored"
    boundary: GeoJSONPolygon
    observation_schedule_hours: float | None = Field(default=None, gt=0, le=720)


class AreaUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    boundary: GeoJSONPolygon | None = None
    observation_schedule_hours: float | None = Field(default=None, gt=0, le=720)


# ------------------------------------------------------------------ sources


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    config_status: Literal["configured", "disabled"] | None = None
    expected_interval_s: int | None = Field(default=None, ge=10, le=7 * 86400)
    reliability_notes: str | None = Field(default=None, max_length=500)


class SourceCreate(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    source_type: Literal["weather", "environmental_sensor", "drone_telemetry", "fixed_camera", "aerial_imagery"]
    expected_interval_s: int = Field(default=300, ge=10, le=7 * 86400)
    area_id: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _both(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return self


class ReadingIn(BaseModel):
    """One pushed reading. Units are fixed per field; see docs/REAL_DATA.md."""

    kind: str | None = Field(default=None, max_length=30)
    recorded_at: datetime
    values: dict[str, float | int | str] = Field(default_factory=dict)
    lat: float | None = None
    lon: float | None = None


class ReadingBatch(BaseModel):
    readings: list[ReadingIn] = Field(min_length=1, max_length=500)


# ------------------------------------------------------------------ observations & events


class ObservationCreate(BaseModel):
    data_source_id: str
    area_id: str | None = None
    category: str
    title: str = Field(min_length=5, max_length=300)
    description: str = Field(default="", max_length=5000)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    observed_at: datetime
    information_class: Literal["observed_fact", "model_interpretation", "unverified_report"] = "unverified_report"
    assertion: Literal["present", "absent", "unknown"] = "present"
    confidence: float | None = Field(default=None, ge=0, le=1)
    confidence_method: str | None = Field(default=None, max_length=120)
    asset_ids: list[str] = Field(default_factory=list, max_length=20)
    link_to_event: bool = True

    @field_validator("category")
    @classmethod
    def _cat(cls, v):
        if v not in OBSERVATION_CATEGORIES:
            raise ValueError(f"Unknown category; expected one of {sorted(OBSERVATION_CATEGORIES)}")
        return v

    @model_validator(mode="after")
    def _conf(self):
        if self.confidence is not None and not self.confidence_method:
            raise ValueError("A confidence value requires confidence_method (how it was produced)")
        if self.information_class not in INFORMATION_CLASSES:
            raise ValueError("Invalid information_class")
        return self


class ReviewAction(BaseModel):
    decision: Literal["verify", "dismiss", "under_review", "reopen", "archive", "annotate"]
    reason: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _need_reason(self):
        if self.decision in ("verify", "dismiss", "archive") and len(self.reason.strip()) < 5:
            raise ValueError("A reason (≥5 characters) is required to verify, dismiss or archive")
        if self.decision == "annotate" and not self.reason.strip():
            raise ValueError("Annotation text is required")
        return self


class DuplicateResolution(BaseModel):
    action: Literal["confirm_duplicate", "not_duplicate"]
    reason: str = Field(min_length=5, max_length=1000)


class EventLinkRequest(BaseModel):
    observation_id: str
    relation: Literal["supporting", "contradicting"]
    note: str = Field(default="", max_length=400)


# ------------------------------------------------------------------ alerts


class AlertAction(BaseModel):
    action: Literal["acknowledge", "annotate", "escalate", "dismiss", "reopen"]
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _note(self):
        if self.action in ("dismiss", "annotate", "escalate") and len(self.note.strip()) < 3:
            raise ValueError(f"A note is required to {self.action} an alert")
        return self


# ------------------------------------------------------------------ missions


class MissionConstraints(BaseModel):
    max_flight_minutes: float = Field(default=30, ge=1, le=600)
    battery_reserve_pct: float = Field(default=25, ge=10, le=80)
    max_wind_mps: float = Field(default=10, ge=1, le=40)
    altitude_m: float = Field(default=60, ge=10, le=400)
    sidelap_pct: float = Field(default=30, ge=0, le=90)
    no_precipitation: bool = True


class MissionCreate(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=4000)
    objective_type: str
    objective: str = Field(min_length=10, max_length=4000, description="Authorised mission objective")
    area_id: str
    custom_aoi: GeoJSONPolygon | None = None
    planned_start: datetime
    data_source_id: str | None = None
    aircraft_id: str
    constraints: MissionConstraints = Field(default_factory=MissionConstraints)
    required_coverage_pct: float = Field(default=90, ge=10, le=100)
    reviewer_id: str | None = None

    @field_validator("objective_type")
    @classmethod
    def _obj(cls, v):
        if v not in MISSION_OBJECTIVES:
            raise ValueError(f"Objective type must be one of {list(MISSION_OBJECTIVES)}")
        return v

    @field_validator("objective")
    @classmethod
    def _lawful(cls, v):
        banned = ("weapon", "strike", "engage", "target person", "track person", "attack", "surveil individual")
        low = v.lower()
        if any(b in low for b in banned):
            raise ValueError(
                "Objective is outside supported uses (inspection, environmental monitoring, "
                "emergency-response support, protective monitoring of own facilities)"
            )
        return v


class MissionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    objective: str | None = Field(default=None, min_length=10, max_length=4000)
    planned_start: datetime | None = None
    aircraft_id: str | None = None
    constraints: MissionConstraints | None = None
    required_coverage_pct: float | None = Field(default=None, ge=10, le=100)
    reviewer_id: str | None = None

    @field_validator("objective")
    @classmethod
    def _lawful(cls, v):
        return MissionCreate._lawful(v) if v else v


class TeamPlanRequest(BaseModel):
    aircraft_ids: list[str] = Field(min_length=2, max_length=6)

    @field_validator("aircraft_ids")
    @classmethod
    def _distinct(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("Each drone can only be chosen once")
        return v


class LabRequest(BaseModel):
    scenario: Literal["observe", "busy", "town", "site", "crossing", "city"]
    drones: int = Field(default=6, ge=1, le=100)
    seed: int = Field(default=0, ge=0, le=9999)
    energy_weight: float = Field(default=0.8, ge=0, le=1)
    method: Literal["sipp", "ilp", "independent", "dtapp", "pp"] = "sipp"
    rounds: int = Field(default=2, ge=1, le=3)
    zones: int = Field(default=2, ge=0, le=4, description="No-fly zones that open and close; city deliveries only")

    @model_validator(mode="after")
    def _fits(self):
        if self.scenario == "city" and self.method in ("sipp", "ilp"):
            raise ValueError("City deliveries need the DTAPP-IICR or the priority planner")
        if self.scenario != "city" and self.method == "pp":
            raise ValueError("The priority planner only plans city deliveries")
        if self.scenario == "crossing" and self.method == "dtapp":
            raise ValueError("DTAPP-IICR is not available for crossing paths")
        if self.scenario != "city" and self.drones > 80:
            raise ValueError("This mission has room for up to 80 vehicles")
        if self.method == "ilp" and self.scenario not in ("busy", "town", "observe"):
            raise ValueError("Planning all at once with an ILP is only available for flying cars")
        if self.method == "ilp" and self.drones > 8:
            raise ValueError("Planning all at once with an ILP handles up to 8 vehicles")
        if self.method == "independent" and self.scenario == "observe":
            raise ValueError("The observation mission needs a planner that avoids collisions")
        return self


class MissionTransition(BaseModel):
    action: Literal["submit", "approve", "reject", "revise", "start_simulation", "complete", "cancel"]
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _note(self):
        if self.action in ("reject", "cancel") and len(self.note.strip()) < 5:
            raise ValueError(f"A note (≥5 characters) is required to {self.action}")
        return self


class ChecklistItem(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    checked: bool = False
    ref: str | None = None


class ChecklistSection(BaseModel):
    key: str = Field(max_length=40)
    title: str = Field(max_length=120)
    items: list[ChecklistItem] = Field(max_length=60)


class ChecklistUpdate(BaseModel):
    sections: list[ChecklistSection] = Field(max_length=20)


# ------------------------------------------------------------------ analysis


class ComparisonCreate(BaseModel):
    before_asset_id: str
    after_asset_id: str
    title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _different(self):
        if self.before_asset_id == self.after_asset_id:
            raise ValueError("Choose two different images")
        return self


class BBox(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=2)
    h: int = Field(gt=2)


class AnnotationCreate(BaseModel):
    bbox: BBox
    category: str
    title: str = Field(min_length=3, max_length=300)
    note: str = Field(default="", max_length=2000)

    @field_validator("category")
    @classmethod
    def _cat(cls, v):
        if v not in CHANGE_CATEGORIES:
            raise ValueError(f"Category must be one of {list(CHANGE_CATEGORIES)}")
        return v


class FindingReview(BaseModel):
    decision: Literal["accept", "reject", "needs_more_evidence", "recategorize", "annotate"]
    category: str | None = None
    reason: str = Field(default="", max_length=2000)
    linked_evidence: list[str] = Field(default_factory=list, max_length=20)
    create_observation: bool = False

    @model_validator(mode="after")
    def _rules(self):
        if self.decision in ("reject", "recategorize", "accept") and len(self.reason.strip()) < 5:
            raise ValueError(f"A reason (≥5 characters) is required to {self.decision}")
        if self.decision == "recategorize":
            if not self.category or self.category not in CHANGE_CATEGORIES:
                raise ValueError("recategorize requires a valid category")
        return self


class ForecastRun(BaseModel):
    area_id: str
    risk_type: Literal["flood", "fire_weather", "infrastructure"]


class ForecastReview(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


# ------------------------------------------------------------------ reports


class ReportCreate(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    area_id: str | None = None
    period_start: datetime
    period_end: datetime
    event_ids: list[str] | None = None
    comparison_ids: list[str] | None = None
    forecast_ids: list[str] | None = None
    mission_ids: list[str] | None = None
    source_ids: list[str] | None = None
    include_dismissed: bool = False

    @model_validator(mode="after")
    def _period(self):
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        return self


class ReportUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=5, max_length=300)
    analyst_conclusions: str | None = Field(default=None, max_length=20000)


# ------------------------------------------------------------------ assistant


class AssistantQuery(BaseModel):
    message: str = Field(min_length=2, max_length=2000)
    mission_id: str | None = None
    area_id: str | None = None


# ------------------------------------------------------------------ settings & feedback


class FreshnessSettings(BaseModel):
    delayed_factor: float = Field(ge=1, le=20)
    stale_factor: float = Field(ge=1.5, le=100)
    historical_after_hours: float = Field(ge=1, le=720)
    live_max_lag_s: float = Field(ge=10, le=3600)

    @model_validator(mode="after")
    def _order(self):
        if self.stale_factor <= self.delayed_factor:
            raise ValueError("stale_factor must be greater than delayed_factor")
        return self


class DuplicateSettings(BaseModel):
    time_window_min: float = Field(ge=1, le=1440)
    distance_m: float = Field(ge=5, le=5000)
    text_similarity: float = Field(ge=0, le=1)


class ChangeDetectionSettings(BaseModel):
    diff_threshold: float = Field(ge=5, le=120)
    min_region_px: int = Field(ge=20, le=100000)
    significant_change_pct: float = Field(ge=0.05, le=50)


class AlertSettings(BaseModel):
    sensor_zscore: float = Field(ge=1.5, le=10)
    rainfall_rate_mm_h: float = Field(ge=1, le=200)
    forecast_alert_score: float = Field(ge=1, le=100)
    missing_observation_enabled: bool = True


class ForecastSettings(BaseModel):
    stale_input_hours: float = Field(ge=0.5, le=168)


class RetentionSettings(BaseModel):
    telemetry_days: int = Field(ge=1, le=3650)
    observations_days: int = Field(ge=30, le=3650)
    audit_days: int = Field(ge=365, le=3650)


class MapSettings(Open):
    show_reference_tiles: bool = False
    default_zoom: int = Field(default=15, ge=3, le=19)


class AISettings(BaseModel):
    allow_external_llm: bool = False


class OrgSettingsUpdate(BaseModel):
    freshness: FreshnessSettings | None = None
    duplicates: DuplicateSettings | None = None
    change_detection: ChangeDetectionSettings | None = None
    alerts: AlertSettings | None = None
    forecast: ForecastSettings | None = None
    retention: RetentionSettings | None = None
    map: MapSettings | None = None
    ai: AISettings | None = None


class FeedbackCreate(BaseModel):
    page: str = Field(min_length=1, max_length=120)
    category: Literal["bug", "feature_request", "usability", "data_quality", "other"]
    message: str = Field(min_length=5, max_length=4000)


class FeedbackUpdate(BaseModel):
    status: Literal["new", "triaged", "planned", "closed"]


class Message(BaseModel):
    message: str


_ = (Any, dict)
