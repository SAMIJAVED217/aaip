"""Data-source adapter registry.

Adapters are the only place external data enters the platform. In this MVP
every adapter is a *mock* that produces clearly labelled synthetic data. Real
provider adapters implement the same ``poll`` contract (see
docs/ARCHITECTURE.md, "Adding a real integration"), must be explicitly
configured per organisation, and are never enabled by default.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AircraftProfile, DataSource, Mission, MissionRoute, TelemetryReading
from app.services.geo import point
from app.services.missions import simulated_aircraft, simulation_state


@dataclass
class AdapterInfo:
    key: str
    label: str
    simulated: bool
    mode: str  # poll | push | static
    description: str


class BaseAdapter:
    info: AdapterInfo

    def due(self, src: DataSource, now: datetime) -> bool:
        if src.expected_interval_s is None:
            return False
        last = src.last_attempt_at
        if last is None:
            return True
        last = last if last.tzinfo else last.replace(tzinfo=UTC)
        return (now - last).total_seconds() >= src.expected_interval_s * 0.95

    def poll(self, db: Session, src: DataSource, now: datetime) -> int:  # returns readings ingested
        raise NotImplementedError

    def _reading(self, db, src, kind, values, recorded_at, lat=None, lon=None):
        db.add(
            TelemetryReading(
                org_id=src.org_id,
                data_source_id=src.id,
                kind=kind,
                values=values,
                recorded_at=recorded_at,
                ingested_at=datetime.now(UTC),
                location=point(lat, lon) if lat is not None else src.location,
                is_simulated=True,
            )
        )


class SimWeather(BaseAdapter):
    info = AdapterInfo(
        "sim_weather",
        "Simulated weather station",
        True,
        "poll",
        "Diurnal temperature/humidity, gusting south-westerly wind, hourly sample 24 h rain forecast.",
    )

    def poll(self, db, src, now):
        hour = now.hour + now.minute / 60
        rnd = random.Random(int(now.timestamp() // 60))
        cfg = src.config or {}
        temp = 24 + 7 * math.sin((hour - 9) / 24 * 2 * math.pi) + rnd.uniform(-0.6, 0.6)
        rh = max(18, 46 - 18 * math.sin((hour - 9) / 24 * 2 * math.pi) + rnd.uniform(-3, 3))
        wind = max(0.5, cfg.get("wind_base", 6.2) + rnd.uniform(-1.4, 1.8))
        self._reading(
            db,
            src,
            "weather",
            {
                "temp_c": round(temp, 1),
                "rh_pct": round(rh, 1),
                "wind_mps": round(wind, 1),
                "wind_from_deg": round(cfg.get("wind_dir", 250) + rnd.uniform(-15, 15)),
                "rain_mm": 0.0,
                "rain_mm_h": 0.0,
                "pressure_hpa": round(1012 + rnd.uniform(-1, 1), 1),
            },
            now,
        )
        last_fc = db.scalars(
            select(TelemetryReading)
            .where(TelemetryReading.data_source_id == src.id, TelemetryReading.kind == "forecast")
            .order_by(TelemetryReading.recorded_at.desc())
        ).first()
        if not last_fc or (
            now - (last_fc.recorded_at if last_fc.recorded_at.tzinfo else last_fc.recorded_at.replace(tzinfo=UTC))
        ) > timedelta(hours=1):
            self._reading(
                db,
                src,
                "forecast",
                {
                    "rain_24h_mm": cfg.get("forecast_rain_24h_mm", 24.0),
                    "product": "SAMPLE synthetic forecast — not a meteorological model",
                },
                now,
            )
        return 1


class SimTide(BaseAdapter):
    info = AdapterInfo("sim_tide", "Simulated tide gauge", True, "poll", "Semi-diurnal tide (M2, 12.42 h) with noise.")

    def poll(self, db, src, now):
        t = now.timestamp() / 3600
        rnd = random.Random(int(now.timestamp() // 60))
        level = 1.3 + 0.75 * math.sin(2 * math.pi * t / 12.42) + rnd.uniform(-0.04, 0.04)
        self._reading(db, src, "tide", {"level_m": round(level, 3)}, now)
        return 1


class SimSoilDelayed(BaseAdapter):
    info = AdapterInfo(
        "sim_soil_delayed",
        "Simulated soil sensor (batch, delayed)",
        True,
        "poll",
        "Delivers batched readings every 30 min although 5 min is expected — demonstrates DELAYED data.",
    )

    def due(self, src, now):
        last = src.last_attempt_at
        if last is None:
            return True
        last = last if last.tzinfo else last.replace(tzinfo=UTC)
        return (now - last).total_seconds() >= (src.config or {}).get("deliver_every_s", 1800)

    def poll(self, db, src, now):
        n = 0
        for k in range(6, 0, -1):
            t = now - timedelta(minutes=5 * k + 12)
            rnd = random.Random(int(t.timestamp() // 60))
            self._reading(
                db,
                src,
                "soil",
                {
                    "moisture_pct": round(17 + rnd.uniform(-1.5, 1.5), 1),
                    "surface_temp_c": round(38 + rnd.uniform(-2, 3), 1),
                },
                t,
            )
            n += 1
        return n


class SimCamera(BaseAdapter):
    info = AdapterInfo(
        "sim_camera",
        "Simulated fixed camera",
        True,
        "poll",
        "Heartbeat frames (metadata only; no live video in the demo).",
    )

    def poll(self, db, src, now):
        self._reading(db, src, "camera_frame", {"frame": "synthetic-heartbeat", "exposure": "auto"}, now)
        return 1


class SimCameraOutage(BaseAdapter):
    info = AdapterInfo(
        "sim_camera_outage",
        "Simulated fixed camera (outage)",
        True,
        "poll",
        "Always fails with a simulated timeout — demonstrates STALE data handling.",
    )

    def poll(self, db, src, now):
        raise ConnectionError("Connection timed out after 10 s (simulated outage)")


class SimDroneTelemetry(BaseAdapter):
    info = AdapterInfo(
        "sim_drone_telemetry",
        "Simulated drone telemetry",
        True,
        "poll",
        "Positions from mission simulations; docked otherwise. Never connected to a real aircraft.",
    )

    def poll(self, db, src, now):
        n = 0
        flying = db.scalars(
            select(Mission).where(Mission.org_id == src.org_id, Mission.status == "Simulated In Progress")
        ).all()
        routes = {m.id: db.get(MissionRoute, m.selected_route_id) for m in flying if m.selected_route_id}
        for ac in db.scalars(select(AircraftProfile).where(AircraftProfile.telemetry_source_id == src.id)):
            mission = next(
                (m for m in flying if m.org_id == ac.org_id and ac.id in simulated_aircraft(m, routes.get(m.id))), None
            )
            dock = ac.dock_location or {}
            values = {"callsign": ac.callsign, "state": "docked", "battery_pct": 100.0, "alt_m": 0, "speed_mps": 0}
            lat, lon = dock.get("lat"), dock.get("lon")
            if mission and mission.selected_route_id:
                route = db.get(MissionRoute, mission.selected_route_id)
                st = simulation_state(mission, route, now)
                mine = next((d for d in st.get("drones", []) if d["aircraft_id"] == ac.id), None)
                if mine:
                    st = {**st, "position": mine["position"], "battery_pct": mine["battery_pct"]}
                if st.get("position"):
                    lat, lon = st["position"]["lat"], st["position"]["lon"]
                    values.update(
                        {
                            "state": "simulated_mission" if not st["finished"] else "simulated_hover_complete",
                            "mission_id": mission.id,
                            "progress": st["progress"],
                            "battery_pct": st["battery_pct"],
                            "alt_m": mine["alt_m"] if mine else route.metrics.get("altitude_m", 60),
                            "speed_mps": ac.cruise_speed_mps if not st["finished"] else 0,
                        }
                    )
            if lat is not None:
                self._reading(db, src, "drone_position", values, now, lat, lon)
                n += 1
        return n


class SimHeartbeat(BaseAdapter):
    info = AdapterInfo("sim_feed", "Simulated external feed", True, "poll", "Mock feed heartbeat; no new items.")

    def poll(self, db, src, now):
        return 0


class StaticDataset(BaseAdapter):
    info = AdapterInfo("static_dataset", "Static reference dataset", True, "static", "Loaded once at setup.")

    def poll(self, db, src, now):
        return 0


class ManualEntry(BaseAdapter):
    info = AdapterInfo(
        "manual_entry",
        "Manual entry (in-app)",
        False,
        "push",
        "Observations submitted by authorised users in the application.",
    )

    def poll(self, db, src, now):
        return 0


class DevicePush(BaseAdapter):
    info = AdapterInfo(
        "device_push",
        "Real device or feed (sends data to AAIP)",
        False,
        "push",
        "The device posts readings or camera frames using its own key, or a CSV file is imported.",
    )

    def due(self, src, now):
        return False

    def poll(self, db, src, now):
        raise RuntimeError("This source sends data itself; there is nothing to poll")


class NotConfigured(BaseAdapter):
    info = AdapterInfo(
        "unconfigured_provider",
        "External provider (not configured)",
        False,
        "poll",
        "Placeholder for a real provider. Requires credentials and an approved data-sharing agreement.",
    )

    def due(self, src, now):
        return False

    def poll(self, db, src, now):
        raise RuntimeError("Provider not configured")


REGISTRY: dict[str, BaseAdapter] = {
    a.info.key: a
    for a in [
        SimWeather(),
        SimTide(),
        SimSoilDelayed(),
        SimCamera(),
        SimCameraOutage(),
        SimDroneTelemetry(),
        SimHeartbeat(),
        StaticDataset(),
        ManualEntry(),
        DevicePush(),
        NotConfigured(),
    ]
}


def poll_source(db: Session, src: DataSource, now: datetime, force: bool = False) -> dict:
    adapter = REGISTRY.get(src.adapter)
    if adapter is None:
        src.last_error = f"Unknown adapter '{src.adapter}'"
        return {"ok": False, "error": src.last_error}
    if src.config_status != "configured":
        return {"ok": False, "error": f"Source is {src.config_status}"}
    if isinstance(adapter, DevicePush):  # must not touch the source's health
        return (
            {"ok": False, "error": "This source sends data itself; there is nothing to poll"}
            if force
            else {"ok": True, "skipped": True}
        )
    if not force and not adapter.due(src, now):
        return {"ok": True, "skipped": True}
    src.last_attempt_at = now
    try:
        n = adapter.poll(db, src, now)
    except Exception as exc:  # adapter errors are data-quality events, not crashes
        src.last_error = str(exc)[:500]
        return {"ok": False, "error": src.last_error}
    src.last_success_at = now
    src.last_error = None
    return {"ok": True, "ingested": n}
