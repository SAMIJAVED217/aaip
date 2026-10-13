"""Background tick for demo organisations: polls mock adapters, refreshes
forecasts hourly and re-evaluates alerts. Disabled in production by config."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.domain import merged_settings
from app.models import DataSource, MonitoredArea, Organization, RiskForecast
from app.services import alerts, forecasting
from app.services.adapters import poll_source

log = logging.getLogger("aaip.simulator")


def tick(now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    summary = {}
    with SessionLocal() as db:
        for org in db.scalars(select(Organization).where(Organization.is_demo.is_(True))):
            settings = merged_settings(org.settings)
            for src in db.scalars(select(DataSource).where(DataSource.org_id == org.id)):
                poll_source(db, src, now)
            db.flush()
            for area in db.scalars(
                select(MonitoredArea).where(MonitoredArea.org_id == org.id, MonitoredArea.kind == "monitored")
            ):
                for rtype in forecasting.AREA_RISKS.get(area.id, []):
                    last = db.scalars(
                        select(RiskForecast)
                        .where(RiskForecast.area_id == area.id, RiskForecast.risk_type == rtype)
                        .order_by(RiskForecast.generated_at.desc())
                    ).first()
                    if last is None or (now - last.generated_at) > timedelta(hours=1):
                        forecasting.run_forecast(db, org.id, area, rtype, settings, now)
            db.flush()
            summary[org.id] = alerts.evaluate(db, org.id, settings, now)
            db.commit()
    return summary


class SimulatorThread(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="aaip-simulator")
        self._stop = threading.Event()

    def run(self):
        interval = get_settings().simulator_interval_s
        while not self._stop.wait(interval):
            try:
                tick()
            except Exception:  # keep the demo alive; errors are logged
                log.exception("simulator tick failed")

    def stop(self):
        self._stop.set()
