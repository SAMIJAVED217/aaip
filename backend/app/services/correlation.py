"""Duplicate detection and conflicting-report detection.

Duplicates are *flagged*, never deleted: an observation gets ``duplicate_of_id``
and a score, and an analyst decides. Conflicts are recorded by linking the
disagreeing observation to the event as ``contradicting`` evidence and setting
the event status to ``Conflicting``; both accounts stay visible and no
definitive answer is invented.
"""

from __future__ import annotations

from datetime import timedelta
from difflib import SequenceMatcher

from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.models import Event, EventObservation, Observation

COMPATIBLE = {
    "flooding": {"flooding"},
    "fire_smoke": {"fire_smoke", "thermal_anomaly"},
    "thermal_anomaly": {"thermal_anomaly", "fire_smoke"},
    "blocked_access": {"blocked_access"},
}


def text_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_duplicates(db: Session, obs: Observation, settings: dict) -> list[tuple[Observation, float, dict]]:
    """Candidates that are close in time and space, same category, similar text."""
    cfg = settings["duplicates"]
    window = timedelta(minutes=cfg["time_window_min"])
    q = select(
        Observation,
        func.ST_Distance(cast(Observation.location, Geography), cast(obs.location, Geography)).label("dist"),
    ).where(
        Observation.org_id == obs.org_id,
        Observation.id != obs.id,
        Observation.category == obs.category,
        Observation.assertion == obs.assertion,
        Observation.observed_at.between(obs.observed_at - window, obs.observed_at + window),
        func.ST_DWithin(cast(Observation.location, Geography), cast(obs.location, Geography), cfg["distance_m"]),
        Observation.status != "Dismissed",
    )
    out = []
    for other, dist in db.execute(q).all():
        sim = text_similarity(f"{obs.title} {obs.description}", f"{other.title} {other.description}")
        if sim < cfg["text_similarity"]:
            continue
        dt_min = abs((obs.observed_at - other.observed_at).total_seconds()) / 60
        score = round(0.4 * sim + 0.3 * (1 - dist / cfg["distance_m"]) + 0.3 * (1 - dt_min / cfg["time_window_min"]), 3)
        out.append(
            (
                other,
                score,
                {
                    "distance_m": round(float(dist), 1),
                    "minutes_apart": round(dt_min, 1),
                    "text_similarity": round(sim, 3),
                },
            )
        )
    out.sort(key=lambda t: t[1], reverse=True)
    return out


def flag_duplicates(db: Session, obs: Observation, settings: dict) -> dict | None:
    cands = find_duplicates(db, obs, settings)
    if not cands:
        return None
    # the later-ingested observation is flagged as the possible duplicate of the earlier one
    other, score, detail = cands[0]
    later, earlier = (obs, other) if obs.ingested_at >= other.ingested_at else (other, obs)
    later.duplicate_of_id = earlier.id
    later.duplicate_score = score
    return {"observation_id": later.id, "duplicate_of": earlier.id, "score": score, **detail}


def find_matching_event(db: Session, obs: Observation, settings: dict, hours: float = 6) -> Event | None:
    cats = COMPATIBLE.get(obs.category, {obs.category})
    q = (
        select(Event)
        .where(
            Event.org_id == obs.org_id,
            Event.category.in_(cats),
            Event.status.not_in(["Dismissed", "Archived"]),
            Event.last_observed_at >= obs.observed_at - timedelta(hours=hours),
            func.ST_DWithin(cast(Event.location, Geography), cast(obs.location, Geography), 200),
        )
        .order_by(Event.last_observed_at.desc())
    )
    return db.scalars(q).first()


def attach_to_event(db: Session, obs: Observation, event: Event) -> dict:
    """Link an observation to an event; record contradiction if its assertion disagrees."""
    supporting = db.scalars(
        select(Observation)
        .join(EventObservation, EventObservation.observation_id == Observation.id)
        .where(EventObservation.event_id == event.id, EventObservation.relation == "supporting")
    ).all()
    event_assertion = supporting[0].assertion if supporting else obs.assertion
    relation = "supporting" if obs.assertion == event_assertion or obs.assertion == "unknown" else "contradicting"
    db.merge(
        EventObservation(
            event_id=event.id,
            observation_id=obs.id,
            relation=relation,
            note="auto-linked by time/location/category match",
        )
    )
    obs.event_id = event.id
    if obs.observed_at < (event.first_observed_at or obs.observed_at):
        event.first_observed_at = obs.observed_at
    if obs.observed_at > (event.last_observed_at or obs.observed_at):
        event.last_observed_at = obs.observed_at
    conflict = relation == "contradicting"
    if conflict:
        event.status = "Conflicting"
        obs.status = "Conflicting"
    return {"event_id": event.id, "relation": relation, "conflict": conflict}


def event_evidence(db: Session, event_id: str) -> dict:
    rows = db.execute(
        select(Observation, EventObservation.relation, EventObservation.note)
        .join(EventObservation, EventObservation.observation_id == Observation.id)
        .where(EventObservation.event_id == event_id)
        .order_by(Observation.observed_at)
    ).all()
    return {
        "supporting": [(o, note) for o, rel, note in rows if rel == "supporting"],
        "contradicting": [(o, note) for o, rel, note in rows if rel == "contradicting"],
    }
