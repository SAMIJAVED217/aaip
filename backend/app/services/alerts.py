"""Rule-based anomaly and data-quality alerts.

Every alert carries a human-readable reason. Alerts are de-duplicated by a key
so re-evaluation updates rather than spams; conditions that clear move the alert
to ``resolved`` (dismissed alerts stay dismissed).
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Alert,
    DataSource,
    Event,
    ImageComparison,
    MonitoredArea,
    Observation,
    RiskForecast,
    TelemetryReading,
)
from app.services.freshness import fmt_age, source_health

VISUAL_CATEGORIES_EXCLUDED = {"environmental_reading", "sensor_anomaly"}


def _raise(
    db: Session,
    org_id: str,
    key: str,
    *,
    alert_type: str,
    severity: str,
    title: str,
    reason: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    area_id: str | None = None,
) -> Alert:
    a = db.scalars(select(Alert).where(Alert.org_id == org_id, Alert.dedupe_key == key)).first()
    if a is None:
        a = Alert(
            org_id=org_id,
            dedupe_key=key,
            alert_type=alert_type,
            severity=severity,
            title=title,
            reason=reason,
            entity_type=entity_type,
            entity_id=entity_id,
            area_id=area_id,
            status="open",
            notes=[],
        )
        db.add(a)
        db.flush()
        return a
    if a.status == "resolved":
        a.status = "open"
        a.notes = a.notes + [{"at": datetime.now(UTC).isoformat(), "by": "system", "text": "Condition re-occurred"}]
    a.title, a.reason = title, reason
    if a.status != "escalated":
        a.severity = severity
    return a


def _resolve(db: Session, org_id: str, key: str, why: str) -> None:
    a = db.scalars(select(Alert).where(Alert.org_id == org_id, Alert.dedupe_key == key)).first()
    if a and a.status in ("open", "acknowledged", "escalated"):
        a.status = "resolved"
        a.notes = a.notes + [{"at": datetime.now(UTC).isoformat(), "by": "system", "text": why}]


def evaluate(db: Session, org_id: str, settings: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    cfg = settings["alerts"]
    counts: dict[str, int] = {}

    def bump(k):
        counts[k] = counts.get(k, 0) + 1

    # 1. stale / offline sources
    for src in db.scalars(select(DataSource).where(DataSource.org_id == org_id)):
        h = source_health(src, settings, now)
        key = f"stale_source:{src.id}"
        if h["status"] in ("stale", "offline") and src.config_status == "configured":
            _raise(
                db,
                org_id,
                key,
                alert_type="stale_source",
                severity="warning",
                title=f"{src.name} is {h['status'].upper()}",
                reason=f"{h['reason']}. Data from this source may no longer reflect current conditions; "
                "assessments depending on it are flagged.",
                entity_type="data_source",
                entity_id=src.id,
                area_id=src.area_id,
            )
            bump("stale_source")
        elif h["status"] in ("online", "delayed"):
            _resolve(db, org_id, key, f"Source back to {h['status']}")

    # 2. conflicting reports
    for ev in db.scalars(select(Event).where(Event.org_id == org_id)):
        key = f"conflict:{ev.id}"
        if ev.status == "Conflicting":
            _raise(
                db,
                org_id,
                key,
                alert_type="conflicting_reports",
                severity="warning",
                title=f"Conflicting reports: {ev.title}",
                reason="At least one observation contradicts the supporting evidence for this event. "
                "Both accounts are preserved; analyst verification required.",
                entity_type="event",
                entity_id=ev.id,
                area_id=ev.area_id,
            )
            bump("conflict")
        else:
            _resolve(db, org_id, key, f"Event status now {ev.status}")

    # 3. significant change between inspections
    thr = settings["change_detection"]["significant_change_pct"]
    for cmp in db.scalars(
        select(ImageComparison).where(ImageComparison.org_id == org_id, ImageComparison.status == "completed")
    ):
        pct = (cmp.stats or {}).get("changed_pixel_pct", 0)
        if pct >= thr:
            _raise(
                db,
                org_id,
                f"change:{cmp.id}",
                alert_type="significant_change",
                severity="warning",
                title=f"Significant visual change: {cmp.title}",
                reason=f"{pct:.1f}% of pixels changed (threshold {thr}%) across "
                f"{cmp.stats.get('region_count', 0)} region(s). Findings await analyst review.",
                entity_type="comparison",
                entity_id=cmp.id,
                area_id=cmp.area_id,
            )
            bump("significant_change")

    # 4. sensor anomalies (z-score of latest reading vs previous 24 h)
    for src in db.scalars(
        select(DataSource).where(DataSource.org_id == org_id, DataSource.source_type == "environmental_sensor")
    ):
        rows = list(
            db.scalars(
                select(TelemetryReading)
                .where(
                    TelemetryReading.data_source_id == src.id, TelemetryReading.recorded_at >= now - timedelta(hours=24)
                )
                .order_by(TelemetryReading.recorded_at)
            )
        )
        rows = [r for r in rows if r.kind == rows[-1].kind]
        if len(rows) < 8 or rows[-1].kind not in ("tide", "soil"):
            continue
        field = "level_m" if rows[-1].kind == "tide" else "moisture_pct"
        hist = [float(r.values.get(field, 0)) for r in rows[:-1]]
        latest = float(rows[-1].values.get(field, 0))
        sd = statistics.pstdev(hist) or 1e-6
        z = (latest - statistics.mean(hist)) / sd
        key = f"anomaly:{src.id}"
        if abs(z) >= cfg["sensor_zscore"]:
            _raise(
                db,
                org_id,
                key,
                alert_type="sensor_anomaly",
                severity="warning",
                title=f"Unexpected reading from {src.name}",
                reason=f"Latest {field} = {latest:.2f} is {z:+.1f} standard deviations from the 24 h mean "
                f"{statistics.mean(hist):.2f} (threshold ±{cfg['sensor_zscore']}). Could be a real event or "
                "a sensor fault; corroborate before acting.",
                entity_type="data_source",
                entity_id=src.id,
                area_id=src.area_id,
            )
            bump("sensor_anomaly")

    # 5. sudden environmental change (rain rate)
    wx = db.scalars(
        select(TelemetryReading).where(
            TelemetryReading.org_id == org_id,
            TelemetryReading.kind == "weather",
            TelemetryReading.recorded_at >= now - timedelta(hours=1),
        )
    ).all()
    rain_1h = sum(float(r.values.get("rain_mm", 0)) for r in wx)
    if rain_1h >= cfg["rainfall_rate_mm_h"]:
        _raise(
            db,
            org_id,
            "rain_rate",
            alert_type="sudden_environmental_change",
            severity="warning",
            title="Heavy rainfall rate",
            reason=f"{rain_1h:.1f} mm in the last hour (threshold {cfg['rainfall_rate_mm_h']} mm/h).",
        )
        bump("rain")
    else:
        _resolve(db, org_id, "rain_rate", "Rain rate below threshold")

    # 6. missing scheduled observations
    if cfg.get("missing_observation_enabled", True):
        for area in db.scalars(
            select(MonitoredArea).where(MonitoredArea.org_id == org_id, MonitoredArea.kind == "monitored")
        ):
            if not area.observation_schedule_hours:
                continue
            last = db.scalars(
                select(Observation)
                .where(
                    Observation.org_id == org_id,
                    Observation.area_id == area.id,
                    Observation.category.not_in(VISUAL_CATEGORIES_EXCLUDED),
                    Observation.information_class == "observed_fact",
                    Observation.data_source_id.in_(
                        select(DataSource.id).where(
                            DataSource.source_type.in_(["drone_telemetry", "aerial_imagery", "fixed_camera"])
                        )
                    ),
                )
                .order_by(Observation.observed_at.desc())
            ).first()
            key = f"missing_obs:{area.id}"
            age = (
                (
                    now - (last.observed_at if last.observed_at.tzinfo else last.observed_at.replace(tzinfo=UTC))
                ).total_seconds()
                if last
                else None
            )
            if age is None or age > area.observation_schedule_hours * 3600:
                _raise(
                    db,
                    org_id,
                    key,
                    alert_type="missing_scheduled_observation",
                    severity="info",
                    title=f"Scheduled observation overdue: {area.name}",
                    reason=f"Schedule requires a direct visual observation every {area.observation_schedule_hours:.0f} h; "
                    f"last was {fmt_age(age)} ago."
                    if age
                    else "No direct visual observation on record.",
                    entity_type="area",
                    entity_id=area.id,
                    area_id=area.id,
                )
                bump("missing_obs")
            else:
                _resolve(db, org_id, key, "Observation received within schedule")

    # 7. forecasts: incomplete data / elevated score (latest per area+type)
    latest: dict[tuple[str, str], RiskForecast] = {}
    for fc in db.scalars(select(RiskForecast).where(RiskForecast.org_id == org_id).order_by(RiskForecast.generated_at)):
        latest[(fc.area_id, fc.risk_type)] = fc
    for (area_id, rtype), fc in latest.items():
        stale = [i for i in fc.inputs if i.get("freshness") == "stale"]
        key = f"forecast_incomplete:{area_id}:{rtype}"
        if fc.missing_inputs or stale:
            names = [m["label"] for m in fc.missing_inputs] + [f"{s['label']} (stale)" for s in stale]
            _raise(
                db,
                org_id,
                key,
                alert_type="forecast_incomplete_data",
                severity="info",
                title=f"{rtype.replace('_', ' ').title()} indicator based on incomplete data",
                reason=f"Missing/stale inputs: {', '.join(names)}. Score band {fc.band_low:.0f}–{fc.band_high:.0f}.",
                entity_type="forecast",
                entity_id=fc.id,
                area_id=area_id,
            )
            bump("forecast_incomplete")
        else:
            _resolve(db, org_id, key, "All forecast inputs present and fresh")
        hk = f"forecast_high:{area_id}:{rtype}"
        if fc.score >= cfg["forecast_alert_score"]:
            _raise(
                db,
                org_id,
                hk,
                alert_type="elevated_risk_indicator",
                severity="warning",
                title=f"{rtype.replace('_', ' ').title()} indicator {fc.category.upper()} ({fc.score:.0f})",
                reason=f"Rule score {fc.score:.0f} ≥ alert threshold {cfg['forecast_alert_score']:.0f}. This is a "
                "triage indicator, not a prediction of an event.",
                entity_type="forecast",
                entity_id=fc.id,
                area_id=area_id,
            )
            bump("forecast_high")
        else:
            _resolve(db, org_id, hk, "Indicator below threshold")

    # 8. possible duplicates
    for o in db.scalars(
        select(Observation).where(Observation.org_id == org_id, Observation.duplicate_of_id.is_not(None))
    ):
        key = f"duplicate:{o.id}"
        if o.status != "Dismissed":
            _raise(
                db,
                org_id,
                key,
                alert_type="possible_duplicate",
                severity="info",
                title=f"Possible duplicate: {o.id} ≈ {o.duplicate_of_id}",
                reason=f"Similar category, time, location and text (score {o.duplicate_score:.2f}). Flagged only — "
                "no evidence was removed.",
                entity_type="observation",
                entity_id=o.id,
                area_id=o.area_id,
            )
            bump("duplicate")
        else:
            _resolve(db, org_id, key, "Observation dismissed")
    db.flush()
    return counts
