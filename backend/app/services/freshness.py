"""Data-source health and information-freshness classification."""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import DataSource, Observation


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def source_health(src: DataSource, settings: dict, now: datetime | None = None) -> dict:
    """Classify a source as online / delayed / stale / offline / unavailable / static.

    * unavailable – not configured or disabled
    * static      – a reference dataset with no expected update interval
    * on_demand   – human-submitted reports (no schedule)
    * online      – last success within ``delayed_factor`` x expected interval
    * delayed     – within ``stale_factor`` x expected interval
    * stale       – older than that (data may no longer reflect conditions)
    * offline     – never delivered data, or the adapter is reporting an error
    """
    now = now or datetime.now(UTC)
    f = settings["freshness"]
    last = _aware(src.last_success_at)
    age_s = (now - last).total_seconds() if last else None

    if src.config_status != "configured":
        status, reason = "unavailable", f"Source is {src.config_status.replace('_', ' ')}"
    elif src.expected_interval_s is None and src.source_type in ("human_report",):
        status, reason = "on_demand", "Receives reports when users submit them (no schedule)"
    elif src.expected_interval_s is None:
        status, reason = "static", "Reference dataset (no update schedule)"
    elif last is None:
        status, reason = "offline", "No data has been received from this source"
    elif src.last_error and age_s > src.expected_interval_s * f["delayed_factor"]:
        status, reason = ("stale" if age_s > src.expected_interval_s * f["stale_factor"] else "offline"), src.last_error
    elif age_s <= src.expected_interval_s * f["delayed_factor"]:
        status, reason = "online", "Receiving data on schedule"
    elif age_s <= src.expected_interval_s * f["stale_factor"]:
        status, reason = (
            "delayed",
            f"Last update {fmt_age(age_s)} ago (expected every {fmt_age(src.expected_interval_s)})",
        )
    else:
        status, reason = "stale", f"No update for {fmt_age(age_s)} (expected every {fmt_age(src.expected_interval_s)})"

    return {
        "status": status,
        "reason": reason,
        "age_seconds": round(age_s) if age_s is not None else None,
        "last_success_at": last.isoformat() if last else None,
        "is_simulated": src.is_simulated,
    }


def observation_temporal_class(obs: Observation, settings: dict, now: datetime | None = None) -> dict:
    """Live / delayed / historical, always paired with a simulated flag."""
    now = now or datetime.now(UTC)
    f = settings["freshness"]
    observed, ingested = _aware(obs.observed_at), _aware(obs.ingested_at) or now
    lag_s = max(0.0, (ingested - observed).total_seconds())
    age_h = (now - observed).total_seconds() / 3600
    if age_h > f["historical_after_hours"]:
        cls = "historical"
    elif lag_s > f["live_max_lag_s"]:
        cls = "delayed"
    else:
        cls = "live"
    return {"temporal_class": cls, "ingest_lag_s": round(lag_s), "simulated": obs.is_simulated}


def fmt_age(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    s = int(seconds)
    if s < 90:
        return f"{s}s"
    if s < 5400:
        return f"{s // 60} min"
    if s < 172800:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.1f} d"
