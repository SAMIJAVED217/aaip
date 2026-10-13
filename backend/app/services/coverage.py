"""Which sectors of a monitored area have (not) been directly observed recently."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from shapely.geometry import shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DataSource, MonitoredArea, Observation
from app.services.geo import from_geom

DIRECT_SOURCE_TYPES = ("drone_telemetry", "aerial_imagery", "fixed_camera")


def sector_coverage(db: Session, area: MonitoredArea, hours: float = 24, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    since = now - timedelta(hours=hours)
    rows = db.execute(
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(
            Observation.org_id == area.org_id,
            Observation.area_id == area.id,
            Observation.status != "Dismissed",
        )
        .order_by(Observation.observed_at.desc())
    ).all()
    out = []
    for sec in area.sectors or []:
        poly = shape(sec["polygon"])
        inside = [(o, s) for o, s in rows if from_geom(o.location) is not None and poly.contains(from_geom(o.location))]
        direct = [
            (o, s) for o, s in inside if s.source_type in DIRECT_SOURCE_TYPES and o.information_class == "observed_fact"
        ]
        recent = [
            (o, s)
            for o, s in direct
            if (o.observed_at if o.observed_at.tzinfo else o.observed_at.replace(tzinfo=UTC)) >= since
        ]
        last = direct[0][0].observed_at if direct else None
        out.append(
            {
                "sector_id": sec["id"],
                "name": sec["name"],
                "observed_recently": bool(recent),
                "last_direct_observation_at": last.isoformat() if last else None,
                "last_direct_observation_id": direct[0][0].id if direct else None,
                "recent_observation_ids": [o.id for o, _ in recent],
                "other_reports_ids": [o.id for o, s in inside if (o, s) not in direct][:10],
            }
        )
    return out
