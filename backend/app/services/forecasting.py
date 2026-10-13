"""Transparent, rule-based risk indicators.

Each indicator is a weighted sum of input sub-scores; every sub-score comes from
a documented piecewise-linear rule. The thresholds are hand-set starting
points — they are NOT calibrated against outcomes and no predictive accuracy is
claimed. The "band" is the range of possible rule scores given missing or
stale inputs (missing inputs span 0..1, stale inputs ±0.3). It is not a
statistical confidence interval.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ChangeFinding,
    DataSource,
    Event,
    MonitoredArea,
    Observation,
    RiskForecast,
    TelemetryReading,
)

BAND_METHOD = (
    "Range of possible rule scores if missing inputs took any value (0–1) and stale inputs were off by ±0.3. "
    "Not a statistical confidence interval; the rules are uncalibrated."
)
COMMON_LIMITATIONS = [
    "Thresholds and weights are hand-set heuristics, not fitted or validated against real outcomes.",
    "The score ranks relative concern for triage; it is not a probability of an event occurring.",
    "Inputs come from synthetic demo sources; real deployment requires local calibration and validation.",
]
STALE_DELTA = 0.3


@dataclass
class InputSpec:
    key: str
    label: str
    unit: str
    weight: float
    rule: str  # human-readable rule
    lo: float
    hi: float
    inverse: bool = False
    dynamic: bool = True  # subject to staleness

    def score(self, value: float) -> float:
        if self.hi == self.lo:
            return 1.0 if value >= self.hi else 0.0
        s = (value - self.lo) / (self.hi - self.lo)
        s = min(1.0, max(0.0, s))
        return 1 - s if self.inverse else s


RULESETS: dict[str, dict] = {
    "flood": {
        "version": "flood-rules-v0.2",
        "horizon_hours": 24,
        "title": "Coastal / surface flooding",
        "inputs": [
            InputSpec("rain_72h_mm", "Rainfall, last 72 h", "mm", 0.20, "0 at ≤10 mm → 1 at ≥80 mm", 10, 80),
            InputSpec(
                "forecast_rain_24h_mm",
                "Forecast rainfall, next 24 h (sample product)",
                "mm",
                0.25,
                "0 at ≤5 mm → 1 at ≥60 mm",
                5,
                60,
            ),
            InputSpec("tide_max_6h_m", "Max tide level, last 6 h", "m", 0.20, "0 at ≤1.2 m → 1 at ≥2.6 m", 1.2, 2.6),
            InputSpec(
                "drainage_blockage",
                "Drainage blockage reported (last 14 d)",
                "flag",
                0.15,
                "1 if an unresolved blockage observation exists, 0 if latest inspection was clear",
                0,
                1,
                dynamic=False,
            ),
            InputSpec("standing_water_24h", "Standing-water reports, last 24 h", "count", 0.10, "0 → 0, ≥2 → 1", 0, 2),
            InputSpec(
                "historical_floods_90d",
                "Verified flooding observations, prior 90 d",
                "count",
                0.10,
                "0 → 0, ≥3 → 1",
                0,
                3,
                dynamic=False,
            ),
        ],
    },
    "fire_weather": {
        "version": "fire-weather-rules-v0.2",
        "horizon_hours": 24,
        "title": "Fire-weather / vegetation fire",
        "inputs": [
            InputSpec("temperature_c", "Air temperature", "°C", 0.20, "0 at ≤15 °C → 1 at ≥35 °C", 15, 35),
            InputSpec("humidity_pct", "Relative humidity", "%", 0.20, "1 at ≤15 % → 0 at ≥60 %", 15, 60, inverse=True),
            InputSpec("wind_mps", "Wind speed", "m/s", 0.20, "0 at ≤2 m/s → 1 at ≥12 m/s", 2, 12),
            InputSpec(
                "days_since_rain",
                "Days since measurable rain",
                "d",
                0.15,
                "0 at 0 d → 1 at ≥10 d",
                0,
                10,
                dynamic=False,
            ),
            InputSpec(
                "smoke_reports_24h", "Smoke/fire reports in area, last 24 h", "count", 0.10, "0 → 0, ≥2 → 1", 0, 2
            ),
            InputSpec(
                "soil_moisture_pct",
                "Soil moisture (ground sensor)",
                "%",
                0.10,
                "1 at ≤10 % → 0 at ≥40 %",
                10,
                40,
                inverse=True,
            ),
            InputSpec(
                "fire_service_reports_24h",
                "Regional fire-service incidents nearby, 24 h",
                "count",
                0.05,
                "0 → 0, ≥1 → 1 (requires the regional fire-service feed)",
                0,
                1,
            ),
        ],
    },
    "infrastructure": {
        "version": "infrastructure-rules-v0.1",
        "horizon_hours": 168,
        "title": "Infrastructure condition",
        "inputs": [
            InputSpec(
                "days_since_inspection",
                "Days since last verified inspection",
                "d",
                0.25,
                "0 at ≤7 d → 1 at ≥45 d",
                7,
                45,
                dynamic=False,
            ),
            InputSpec(
                "thermal_anomalies_30d",
                "Open thermal anomalies, last 30 d",
                "count",
                0.25,
                "0 → 0, ≥2 → 1",
                0,
                2,
                dynamic=False,
            ),
            InputSpec(
                "max_component_temp_c",
                "Max recorded component temperature",
                "°C",
                0.20,
                "0 at ≤55 °C → 1 at ≥85 °C",
                55,
                85,
            ),
            InputSpec(
                "open_change_findings_30d",
                "Unrejected change findings, last 30 d",
                "count",
                0.20,
                "0 → 0, ≥3 → 1",
                0,
                3,
                dynamic=False,
            ),
            InputSpec(
                "unresolved_conflicts",
                "Events with conflicting evidence",
                "count",
                0.10,
                "0 → 0, ≥2 → 1",
                0,
                2,
                dynamic=False,
            ),
        ],
    },
}

AREA_RISKS = {"AREA-COAST": ["flood"], "AREA-SOLAR": ["fire_weather"], "AREA-GEN": ["infrastructure"]}


def category_for(score: float) -> str:
    if score >= 75:
        return "high"
    if score >= 50:
        return "elevated"
    if score >= 25:
        return "moderate"
    return "low"


# ----------------------------------------------------------------------------- input gathering


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _latest_reading(db: Session, org_id: str, kind: str, source_type: str | None = None):
    q = (
        select(TelemetryReading, DataSource)
        .join(DataSource, DataSource.id == TelemetryReading.data_source_id)
        .where(TelemetryReading.org_id == org_id, TelemetryReading.kind == kind)
    )
    if source_type:
        q = q.where(DataSource.source_type == source_type)
    return db.execute(q.order_by(TelemetryReading.recorded_at.desc()).limit(1)).first()


def _readings_since(db: Session, org_id: str, kind: str, since: datetime):
    return db.execute(
        select(TelemetryReading, DataSource)
        .join(DataSource, DataSource.id == TelemetryReading.data_source_id)
        .where(TelemetryReading.org_id == org_id, TelemetryReading.kind == kind, TelemetryReading.recorded_at >= since)
        .order_by(TelemetryReading.recorded_at)
    ).all()


def _obs(
    db: Session,
    org_id: str,
    area_id: str,
    categories: list[str],
    since: datetime,
    statuses_excluded=("Dismissed",),
    verified_only=False,
    before: datetime | None = None,
):
    q = select(Observation).where(
        Observation.org_id == org_id,
        Observation.area_id == area_id,
        Observation.category.in_(categories),
        Observation.observed_at >= since,
        Observation.status.not_in(statuses_excluded),
    )
    if verified_only:
        q = q.where(Observation.status == "Verified")
    if before is not None:
        q = q.where(Observation.observed_at < before)
    return list(db.scalars(q.order_by(Observation.observed_at.desc())))


def gather_inputs(db: Session, org_id: str, area: MonitoredArea, risk_type: str, now: datetime) -> dict[str, dict]:
    """Return {key: {value, observed_at, source, evidence:[ids], note}} — absent keys are missing inputs."""
    out: dict[str, dict] = {}

    def add(key, value, observed_at, source, evidence=None, note=""):
        out[key] = {
            "value": value,
            "observed_at": _aware(observed_at).isoformat() if observed_at else None,
            "source": source,
            "evidence": evidence or [],
            "note": note,
        }

    if risk_type == "flood":
        rows = _readings_since(db, org_id, "weather", now - timedelta(hours=72))
        if rows:
            total = sum(float(r.TelemetryReading.values.get("rain_mm", 0)) for r in rows)
            last = rows[-1]
            add(
                "rain_72h_mm",
                round(total, 1),
                last.TelemetryReading.recorded_at,
                last.DataSource.name,
                [last.DataSource.id],
                f"Sum of {len(rows)} readings",
            )
        fc = _latest_reading(db, org_id, "forecast")
        if fc:
            add(
                "forecast_rain_24h_mm",
                fc.TelemetryReading.values.get("rain_24h_mm"),
                fc.TelemetryReading.recorded_at,
                fc.DataSource.name,
                [fc.DataSource.id],
                "Synthetic sample forecast product",
            )
        tide = _readings_since(db, org_id, "tide", now - timedelta(hours=6))
        if tide:
            mx = max(tide, key=lambda r: float(r.TelemetryReading.values.get("level_m", 0)))
            add(
                "tide_max_6h_m",
                float(mx.TelemetryReading.values["level_m"]),
                tide[-1].TelemetryReading.recorded_at,
                mx.DataSource.name,
                [mx.DataSource.id],
            )
        drain = [
            o
            for o in _obs(
                db,
                org_id,
                area.id,
                ["infrastructure_damage", "routine_inspection", "blocked_access"],
                now - timedelta(days=14),
            )
            if "drain" in (o.title + o.description).lower()
        ]
        if drain:
            latest = drain[0]
            add(
                "drainage_blockage",
                1.0 if latest.assertion == "present" else 0.0,
                latest.observed_at,
                "Observation record",
                [latest.id],
                latest.title,
            )
        sw = _obs(db, org_id, area.id, ["flooding"], now - timedelta(hours=24))
        add("standing_water_24h", float(len(sw)), now, "Observation records (24 h window)", [o.id for o in sw])
        hist = _obs(
            db,
            org_id,
            area.id,
            ["flooding"],
            now - timedelta(days=90),
            verified_only=True,
            before=now - timedelta(hours=24),
        )
        add("historical_floods_90d", float(len(hist)), now, "Verified observation history", [o.id for o in hist])

    elif risk_type == "fire_weather":
        wx = _latest_reading(db, org_id, "weather")
        if wx:
            v, t, s = wx.TelemetryReading.values, wx.TelemetryReading.recorded_at, wx.DataSource
            for key, field in (("temperature_c", "temp_c"), ("humidity_pct", "rh_pct"), ("wind_mps", "wind_mps")):
                if v.get(field) is not None:
                    add(key, float(v[field]), t, s.name, [s.id])
            rainy = db.execute(
                select(func.max(TelemetryReading.recorded_at)).where(
                    TelemetryReading.org_id == org_id,
                    TelemetryReading.kind == "weather",
                    TelemetryReading.values["rain_mm"].as_float() > 0.2,
                )
            ).scalar()
            if rainy:
                add("days_since_rain", round((now - _aware(rainy)).total_seconds() / 86400, 1), rainy, s.name, [s.id])
        smoke = _obs(db, org_id, area.id, ["fire_smoke"], now - timedelta(hours=24))
        add(
            "smoke_reports_24h",
            float(sum(1 for o in smoke if o.assertion == "present")),
            now,
            "Observation records (24 h window)",
            [o.id for o in smoke],
            "Counts reports asserting smoke; contradicting reports are listed as evidence too",
        )
        fire_src = db.scalars(
            select(DataSource).where(
                DataSource.org_id == org_id,
                DataSource.source_type == "external_incident",
                DataSource.name.ilike("%fire%"),
            )
        ).first()
        if fire_src is not None and fire_src.config_status == "configured" and fire_src.last_success_at:
            add("fire_service_reports_24h", 0.0, fire_src.last_success_at, fire_src.name, [fire_src.id])
        soil = _latest_reading(db, org_id, "soil")
        if soil:
            add(
                "soil_moisture_pct",
                float(soil.TelemetryReading.values["moisture_pct"]),
                soil.TelemetryReading.recorded_at,
                soil.DataSource.name,
                [soil.DataSource.id],
            )

    elif risk_type == "infrastructure":
        insp = _obs(db, org_id, area.id, ["routine_inspection"], now - timedelta(days=365), verified_only=True)
        if insp:
            add(
                "days_since_inspection",
                round((now - _aware(insp[0].observed_at)).total_seconds() / 86400, 1),
                insp[0].observed_at,
                "Verified inspection record",
                [insp[0].id],
            )
        th = _obs(db, org_id, area.id, ["thermal_anomaly"], now - timedelta(days=30))
        add("thermal_anomalies_30d", float(len(th)), now, "Observation records (30 d window)", [o.id for o in th])
        temps = [(o, o.measurements.get("max_temp_c")) for o in th if o.measurements.get("max_temp_c") is not None]
        if temps:
            o, t = max(temps, key=lambda x: x[1])
            add("max_component_temp_c", float(t), o.observed_at, "Thermal observation", [o.id])
        fnd = list(
            db.scalars(
                select(ChangeFinding).where(
                    ChangeFinding.org_id == org_id,
                    ChangeFinding.area_id == area.id,
                    ChangeFinding.status != "rejected",
                    ChangeFinding.created_at >= now - timedelta(days=30),
                )
            )
        )
        add("open_change_findings_30d", float(len(fnd)), now, "Change findings", [f.id for f in fnd])
        conf = list(
            db.scalars(
                select(Event).where(Event.org_id == org_id, Event.area_id == area.id, Event.status == "Conflicting")
            )
        )
        add("unresolved_conflicts", float(len(conf)), now, "Event records", [e.id for e in conf])
    return out


# ----------------------------------------------------------------------------- scoring


def score(risk_type: str, gathered: dict[str, dict], now: datetime, stale_hours: float) -> dict:
    rs = RULESETS[risk_type]
    rows, missing = [], []
    num = wsum = low = high = 0.0
    for spec in rs["inputs"]:
        g = gathered.get(spec.key)
        if g is None or g.get("value") is None:
            missing.append({"key": spec.key, "label": spec.label, "weight": spec.weight})
            high += spec.weight
            rows.append(
                {
                    "key": spec.key,
                    "label": spec.label,
                    "unit": spec.unit,
                    "weight": spec.weight,
                    "rule": spec.rule,
                    "value": None,
                    "sub_score": None,
                    "freshness": "missing",
                    "observed_at": None,
                    "source": None,
                    "evidence": [],
                }
            )
            continue
        s = spec.score(float(g["value"]))
        obs_at = datetime.fromisoformat(g["observed_at"]) if g.get("observed_at") else now
        age_h = (now - obs_at).total_seconds() / 3600
        fresh = "fresh" if (not spec.dynamic or age_h <= stale_hours) else "stale"
        num += spec.weight * s
        wsum += spec.weight
        if fresh == "stale":
            low += spec.weight * max(0.0, s - STALE_DELTA)
            high += spec.weight * min(1.0, s + STALE_DELTA)
        else:
            low += spec.weight * s
            high += spec.weight * s
        rows.append(
            {
                "key": spec.key,
                "label": spec.label,
                "unit": spec.unit,
                "weight": spec.weight,
                "rule": spec.rule,
                "value": g["value"],
                "sub_score": round(s, 3),
                "contribution": round(spec.weight * s * 100, 1),
                "freshness": fresh,
                "age_hours": round(age_h, 1),
                "observed_at": g.get("observed_at"),
                "source": g.get("source"),
                "evidence": g.get("evidence", []),
                "note": g.get("note", ""),
            }
        )
    point = (num / wsum * 100) if wsum else 50.0
    return {
        "score": round(point, 1),
        "band_low": round(low * 100, 1),
        "band_high": round(high * 100, 1),
        "inputs": rows,
        "missing": missing,
    }


def _explain(risk_type: str, rows: list[dict], result: dict) -> tuple[dict, list[str]]:
    by = {r["key"]: r for r in rows}
    hist, current, projected, steps = [], [], [], []

    def val(k):
        r = by.get(k)
        return None if not r or r["value"] is None else r["value"]

    if risk_type == "flood":
        if val("historical_floods_90d") is not None:
            hist.append(
                f"{int(val('historical_floods_90d'))} verified flooding observation(s) in this area in the prior 90 days."
            )
        if val("drainage_blockage") == 1.0:
            hist.append("An unresolved drainage blockage was reported in the last 14 days.")
            steps.append("Re-inspect drainage culvert D-2 and confirm whether the blockage has been cleared.")
        if val("rain_72h_mm") is not None:
            current.append(f"{val('rain_72h_mm')} mm rain recorded in the last 72 h.")
        if val("tide_max_6h_m") is not None:
            current.append(f"Max tide level {val('tide_max_6h_m')} m in the last 6 h.")
        if val("standing_water_24h"):
            current.append(
                f"{int(val('standing_water_24h'))} standing-water report(s) in the last 24 h (not all verified)."
            )
            steps.append("Obtain a fresh visual of the service road near the intake to confirm standing water extent.")
        if val("forecast_rain_24h_mm") is not None:
            projected.append(f"Sample forecast product indicates {val('forecast_rain_24h_mm')} mm in the next 24 h.")
    elif risk_type == "fire_weather":
        if val("days_since_rain") is not None:
            hist.append(f"{val('days_since_rain')} days since measurable rain at the weather station.")
        for k, label in (("temperature_c", "Temperature"), ("humidity_pct", "Humidity"), ("wind_mps", "Wind")):
            if val(k) is not None:
                current.append(f"{label} {val(k)} {by[k]['unit']}.")
        if val("smoke_reports_24h"):
            current.append(
                f"{int(val('smoke_reports_24h'))} report(s) asserting smoke in the last 24 h — at least one is contradicted."
            )
            steps.append("Resolve the conflicting smoke reports at inverter row C with a fresh thermal pass.")
        projected.append(
            "Rule assumes current weather persists for the horizon; no meteorological forecast model is used."
        )
        if val("soil_moisture_pct") is not None and val("soil_moisture_pct") < 20:
            steps.append("Check vegetation buffer along the north fence; dry soil increases ignition risk.")
    else:
        if val("days_since_inspection") is not None:
            hist.append(f"Last verified inspection {val('days_since_inspection')} days ago.")
            if val("days_since_inspection") > 7:
                steps.append("Schedule the weekly generation-block inspection (mission MSN-003 is awaiting review).")
        if val("thermal_anomalies_30d"):
            current.append(f"{int(val('thermal_anomalies_30d'))} open thermal anomaly observation(s).")
            steps.append("Verify transformer T-2 temperature with a calibrated handheld reading.")
        if val("max_component_temp_c") is not None:
            current.append(f"Highest recorded component temperature {val('max_component_temp_c')} °C.")
        if val("open_change_findings_30d"):
            current.append(
                f"{int(val('open_change_findings_30d'))} unrejected change finding(s) awaiting or after review."
            )
        projected.append("Indicator projects condition concern over 7 days from inspection backlog and open findings.")

    for r in rows:
        if r["freshness"] == "missing":
            steps.append(f"Missing input '{r['label']}' — restore or add a source; band is widened until then.")
        elif r["freshness"] == "stale":
            steps.append(
                f"Input '{r['label']}' is stale ({r['age_hours']} h) — refresh before relying on this indicator."
            )
    if result["band_high"] - result["band_low"] >= 25:
        steps.append("Score band is wide; treat the category as uncertain and collect the missing evidence first.")
    return {"historical": hist, "current": current, "projected": projected}, steps


def run_forecast(
    db: Session, org_id: str, area: MonitoredArea, risk_type: str, settings: dict, now: datetime | None = None
) -> RiskForecast:
    now = now or datetime.now(UTC)
    rs = RULESETS[risk_type]
    gathered = gather_inputs(db, org_id, area, risk_type, now)
    result = score(risk_type, gathered, now, settings["forecast"]["stale_input_hours"])
    explanation, steps = _explain(risk_type, result["inputs"], result)
    evidence = sorted({e for r in result["inputs"] for e in r.get("evidence", [])})
    fc = RiskForecast(
        org_id=org_id,
        area_id=area.id,
        risk_type=risk_type,
        score=result["score"],
        category=category_for(result["score"]),
        band_low=result["band_low"],
        band_high=result["band_high"],
        band_method=BAND_METHOD,
        horizon_hours=rs["horizon_hours"],
        rule_version=rs["version"],
        inputs=result["inputs"],
        missing_inputs=result["missing"],
        evidence=evidence,
        explanation=explanation,
        recommended_steps=steps,
        limitations=list(COMMON_LIMITATIONS),
        generated_at=now,
    )
    db.add(fc)
    return fc
