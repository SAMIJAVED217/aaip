"""Mission-support assistant.

Architecture (each layer separate):
  1. retrieval   – queries this organisation's records only
  2. rules       – deterministic intent handlers that compose answers from
                   retrieved records and cite record IDs
  3. llm (opt.)  – a provider interface; disabled unless configured AND the
                   organisation explicitly allows sending data externally
  4. validation  – every cited ID must exist in the retrieved context; answers
                   with unknown citations are rejected and the rules answer is used
  5. human gate  – the assistant never changes records; it can only *propose*
                   actions that a user confirms in the UI (normal API + RBAC + audit)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    AircraftProfile,
    DataSource,
    Event,
    EventObservation,
    Mission,
    MissionRoute,
    MonitoredArea,
    Observation,
    RiskForecast,
    User,
)
from app.services.coverage import sector_coverage
from app.services.freshness import fmt_age, source_health
from app.services.missions import weather_for_planning

RULES_VERSION = "assistant-rules-v1"


@dataclass
class Answer:
    intent: str
    lines: list[str]
    citations: list[dict] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    uncertainty: list[str] = field(default_factory=list)
    insufficient_evidence: bool = False
    proposed_actions: list[dict] = field(default_factory=list)
    provider: str = RULES_VERSION
    notes: list[str] = field(default_factory=list)

    def cite(self, kind: str, rid: str, label: str) -> str:
        if not any(c["id"] == rid for c in self.citations):
            self.citations.append({"type": kind, "id": rid, "label": label})
        return f"[{rid}]"

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "answer": "\n".join(self.lines),
            "citations": self.citations,
            "assumptions": self.assumptions,
            "uncertainty": self.uncertainty,
            "insufficient_evidence": self.insufficient_evidence,
            "proposed_actions": self.proposed_actions,
            "provider": self.provider,
            "notes": self.notes,
            "generated_at": datetime.now(UTC).isoformat(),
        }


INTENTS = [
    (
        "unobserved_sections",
        r"(not been observed|unobserved|not observed|which (sections|sectors|parts)|coverage gap|blind spot)",
    ),
    ("compare_routes", r"(compare|comparison).*(route|schedule|plan|option)|(route|schedule)s?.*compare"),
    ("battery_assumptions", r"battery|endurance|reserve"),
    ("missing_weather", r"weather|wind|rain|precip"),
    ("preflight_checklist", r"checklist|pre-?flight|safety check"),
    ("post_mission_report", r"post-?mission|after.?action|mission report|generate .*report"),
    ("unresolved_reports", r"unresolved|conflict|open report|pending|disagree"),
    ("summarize_observations", r"summar|overview|what happened|observations|inspection"),
    ("submit_mission", r"submit|send .*review"),
]


def classify(message: str) -> str:
    m = message.lower()
    for intent, pattern in INTENTS:
        if re.search(pattern, m):
            return intent
    return "help"


class Context:
    def __init__(self, db: Session, user: User, mission_id: str | None, area_id: str | None, settings: dict):
        self.db, self.user, self.settings = db, user, settings
        self.mission = None
        if mission_id:
            m = db.get(Mission, mission_id)
            if m and m.org_id == user.org_id:
                self.mission = m
        aid = area_id or (self.mission.area_id if self.mission else None)
        self.area = None
        if aid:
            a = db.get(MonitoredArea, aid)
            if a and a.org_id == user.org_id:
                self.area = a
        self.sources = {s.id: s for s in db.scalars(select(DataSource).where(DataSource.org_id == user.org_id))}

    def areas(self) -> list[MonitoredArea]:
        if self.area:
            return [self.area]
        return list(
            self.db.scalars(
                select(MonitoredArea).where(MonitoredArea.org_id == self.user.org_id, MonitoredArea.kind == "monitored")
            )
        )

    def route(self) -> MissionRoute | None:
        if self.mission and self.mission.selected_route_id:
            return self.db.get(MissionRoute, self.mission.selected_route_id)
        return None


# ----------------------------------------------------------------------------- rules handlers


def _h_summarize(ctx: Context, a: Answer):
    now = datetime.now(UTC)
    since = now - timedelta(hours=24)
    if ctx.mission:
        since = min(since, (ctx.mission.planned_start or now) - timedelta(hours=12))
    q = select(Observation).where(
        Observation.org_id == ctx.user.org_id, Observation.observed_at >= since, Observation.status != "Dismissed"
    )
    if ctx.area:
        q = q.where(Observation.area_id == ctx.area.id)
    obs = list(ctx.db.scalars(q.order_by(Observation.observed_at.desc())))
    scope = ctx.area.name if ctx.area else "all monitored areas"
    if not obs:
        a.insufficient_evidence = True
        a.lines.append(
            f"No observations recorded for {scope} since {since:%Y-%m-%d %H:%M} UTC. I cannot summarise "
            "what was not observed."
        )
        return
    a.lines.append(f"{len(obs)} observation(s) for {scope} since {since:%Y-%m-%d %H:%M} UTC:")
    by_class: dict[str, int] = {}
    for o in obs:
        by_class[o.information_class] = by_class.get(o.information_class, 0) + 1
    for o in obs[:10]:
        src = ctx.sources.get(o.data_source_id)
        tag = {
            "observed_fact": "direct record",
            "model_interpretation": "MODEL INTERPRETATION",
            "unverified_report": "UNVERIFIED REPORT",
        }[o.information_class]
        a.lines.append(
            f"• {o.observed_at:%d %b %H:%M} — {o.title} ({tag}; status {o.status}; source "
            f"{src.name if src else o.data_source_id}) {a.cite('observation', o.id, o.title)}"
        )
    if len(obs) > 10:
        a.lines.append(f"…and {len(obs) - 10} more (see Alerts & Events).")
    a.uncertainty.append(
        f"Composition: {by_class.get('observed_fact', 0)} direct records, "
        f"{by_class.get('model_interpretation', 0)} model interpretations, "
        f"{by_class.get('unverified_report', 0)} unverified reports. Only direct records that are "
        "Verified should be treated as established."
    )
    conf = [o for o in obs if o.status == "Conflicting"]
    if conf:
        a.uncertainty.append(f"{len(conf)} observation(s) are part of unresolved conflicts.")


def _h_unobserved(ctx: Context, a: Answer):
    hours = 24
    any_gap = False
    for area in ctx.areas():
        cov = sector_coverage(ctx.db, area, hours)
        missing = [s for s in cov if not s["observed_recently"]]
        a.cite("area", area.id, area.name)
        if not missing:
            a.lines.append(f"{area.name}: every sector has a direct observation in the last {hours} h.")
            continue
        any_gap = True
        a.lines.append(f"{area.name}: {len(missing)} of {len(cov)} sector(s) have NO direct observation in {hours} h:")
        for s in missing:
            last = s["last_direct_observation_at"]
            ref = (
                f" last {a.cite('observation', s['last_direct_observation_id'], 'last direct observation')}"
                if last
                else ""
            )
            a.lines.append(
                f"  – {s['name']}: last direct observation "
                f"{fmt_age((datetime.now(UTC) - datetime.fromisoformat(last)).total_seconds()) + ' ago' if last else 'never'}{ref}"
            )
    a.assumptions.append(
        "'Direct observation' = an observed_fact record from a drone, aerial imagery or fixed camera "
        "located inside the sector polygon. Human/external reports do not count as coverage."
    )
    a.assumptions.append("Simulated mission flights do not count as observations — they generate no imagery.")
    stale = [
        s
        for s in ctx.sources.values()
        if s.source_type == "fixed_camera" and source_health(s, ctx.settings)["status"] in ("stale", "offline")
    ]
    for s in stale:
        a.uncertainty.append(
            f"{s.name} is {source_health(s, ctx.settings)['status']} — its coverage is currently lost "
            f"{a.cite('data_source', s.id, s.name)}."
        )
    if not any_gap:
        a.notes.append("No gaps found for the selected scope.")


def _h_compare_routes(ctx: Context, a: Answer):
    if not ctx.mission:
        a.insufficient_evidence = True
        a.lines.append("Select a mission first — route comparisons belong to a specific mission plan.")
        return
    m = ctx.mission
    a.cite("mission", m.id, m.name)
    if not m.routes:
        a.insufficient_evidence = True
        a.lines.append(f"{m.id} has no computed routes yet. Run the planning simulator first.")
        return
    a.lines.append(f"Candidate routes for {m.id} ({m.name}) — SIMULATION, not certified flight plans:")

    def band(r):
        return f"wind band {r}" if r else "no wind band"

    for r in m.routes:
        mt = r.metrics
        flag = "RECOMMENDED" if r.recommended else ("feasible" if r.feasible else "NOT feasible")
        a.lines.append(
            f"• {r.name} {a.cite('route', r.id, r.name)}: {mt.get('duration_min')} min "
            f"({band(mt.get('duration_range_min'))}), battery {mt.get('battery_used_pct')}% "
            f"({band(mt.get('battery_range_pct'))}), coverage {mt.get('coverage_pct')}% — {flag}"
        )
        for w in r.warnings[:2]:
            a.lines.append(f"    ⚠ {w}")
    rec = next((r for r in m.routes if r.recommended), None)
    if rec:
        a.lines.append(rec.metrics.get("recommendation_reason", ""))
    a.assumptions.extend(m.routes[0].assumptions[:4])
    a.uncertainty.append("Bands show the effect of wind 2 m/s lighter or 3 m/s stronger than the sampled value.")


def _h_battery(ctx: Context, a: Answer):
    r = ctx.route()
    if not r:
        a.insufficient_evidence = True
        a.lines.append("No selected route — select a mission with a computed route to explain battery estimates.")
        return
    ac = ctx.db.get(AircraftProfile, ctx.mission.aircraft_id)
    mt = r.metrics
    a.cite("mission", ctx.mission.id, ctx.mission.name)
    a.cite("route", r.id, r.name)
    a.cite("aircraft", ac.id, ac.name)
    if mt.get("team"):
        for d in mt["team"]["drones"]:
            a.lines.append(f"• {d['callsign']}: {d['battery_used_pct']}% used, {d['airborne_min']} min in the air.")
        a.lines.append(f"Required reserve for every drone: {mt['reserve_required_pct']:.0f}%.")
        a.assumptions.extend(r.assumptions)
        a.uncertainty.append(
            "No wind band, temperature or battery ageing is modelled; aircraft profiles are synthetic."
        )
        return
    a.lines.append(
        f"Battery estimate for {r.name}: {mt['battery_used_pct']}% used ({mt['energy_wh']} Wh of "
        f"{ac.battery_capacity_wh:.0f} Wh), leaving {mt['battery_remaining_pct']}% vs required reserve "
        f"{mt['reserve_required_pct']:.0f}% → {'OK' if mt['reserve_ok'] else 'RESERVE BREACHED'}."
    )
    if mt.get("battery_range_pct"):
        a.lines.append(f"Range with wind −2/+3 m/s: {mt['battery_range_pct'][0]}–{mt['battery_range_pct'][1]}%.")
    a.lines.append(
        "Method: energy = cruise time × cruise power × wind factor + (climb/descent + turn time) × hover power."
    )
    a.assumptions.extend(r.assumptions)
    a.uncertainty.append(
        "No temperature, battery ageing or payload-mass effects are modelled; the aircraft profile "
        "is synthetic sample data."
    )


def _h_weather(ctx: Context, a: Answer):
    wx = weather_for_planning(ctx.db, ctx.user.org_id, ctx.settings)
    if not wx:
        a.insufficient_evidence = True
        a.lines.append(
            "No weather readings are available. Wind and precipitation inputs are MISSING; planning "
            "estimates assume calm air."
        )
        return
    src = ctx.sources.get(wx["source_id"])
    h = source_health(src, ctx.settings)
    a.lines.append(
        f"Latest weather from {wx['source_name']} {a.cite('data_source', src.id, src.name)} "
        f"({wx['age_label']} old, source status {h['status']}): wind {wx['wind_speed_mps']} m/s from "
        f"{wx['wind_from_deg']}°, precipitation {wx['precip_mm_h']} mm/h."
    )
    missing = [
        "visibility / cloud base (no sensor configured)",
        "gust speed (station reports mean wind only)",
        "wind at flight altitude (surface station only)",
        "temperature at altitude",
    ]
    a.lines.append("Inputs NOT available to the planner: " + "; ".join(missing) + ".")
    fcs = ctx.db.scalars(
        select(RiskForecast)
        .where(RiskForecast.org_id == ctx.user.org_id)
        .order_by(RiskForecast.generated_at.desc())
        .limit(6)
    ).all()
    for f in fcs:
        if f.missing_inputs:
            a.lines.append(
                f"Risk indicator {a.cite('forecast', f.id, f.risk_type)} is missing: "
                + ", ".join(m["label"] for m in f.missing_inputs)
                + "."
            )
            break
    a.uncertainty.append("Surface wind can differ substantially from wind at 60–100 m AGL.")


def _h_checklist(ctx: Context, a: Answer):
    if not ctx.mission:
        a.insufficient_evidence = True
        a.lines.append("Select a mission — checklists are generated from a specific plan.")
        return
    cl = ctx.mission.checklist or {}
    a.cite("mission", ctx.mission.id, ctx.mission.name)
    a.lines.append(cl.get("banner", ""))
    for sec in cl.get("sections", []):
        done = sum(1 for i in sec["items"] if i.get("checked"))
        a.lines.append(f"{sec['title']} ({done}/{len(sec['items'])} checked):")
        for it in sec["items"][:4]:
            a.lines.append(f"  ☐ {it['text']}" if not it.get("checked") else f"  ☑ {it['text']}")
    a.proposed_actions.append(
        {
            "id": "regenerate_checklist",
            "label": "Regenerate checklist from current data",
            "method": "POST",
            "endpoint": f"/api/missions/{ctx.mission.id}/checklist/regenerate",
            "body": {},
            "confirmation_text": "Replace the current checklist (manual edits will be lost)?",
        }
    )


def _h_unresolved(ctx: Context, a: Answer):
    q = select(Event).where(Event.org_id == ctx.user.org_id, Event.status.in_(["Conflicting", "New", "Under Review"]))
    if ctx.area:
        q = q.where(Event.area_id == ctx.area.id)
    evs = list(ctx.db.scalars(q.order_by(Event.status, Event.last_observed_at.desc())))
    if not evs:
        a.lines.append("No unresolved events in scope.")
        return
    a.lines.append(f"{len(evs)} unresolved event(s){' in ' + ctx.area.name if ctx.area else ''}:")
    for e in evs:
        links = ctx.db.execute(select(EventObservation).where(EventObservation.event_id == e.id)).scalars().all()
        sup = [lnk.observation_id for lnk in links if lnk.relation == "supporting"]
        con = [lnk.observation_id for lnk in links if lnk.relation == "contradicting"]
        line = f"• {e.status.upper()}: {e.title} {a.cite('event', e.id, e.title)}"
        if con:
            line += f" — supported by {', '.join(sup)}; contradicted by {', '.join(con)}"
        a.lines.append(line)
    a.uncertainty.append("For conflicting events the platform does not decide which account is correct.")


def _h_post_mission(ctx: Context, a: Answer):
    m = ctx.mission
    if not m:
        a.insufficient_evidence = True
        a.lines.append("Select a mission to summarise.")
        return
    a.cite("mission", m.id, m.name)
    if m.status not in ("Completed", "Report Generated"):
        a.insufficient_evidence = True
        a.lines.append(f"{m.id} is '{m.status}'. A post-mission summary is available after the simulation completes.")
        return
    s = m.summary or {}
    p = s.get("planned", {})
    a.lines.append(
        f"{s.get('label', 'Post-mission summary')} for {m.id}: route {s.get('route', {}).get('name')}, "
        f"{p.get('duration_min')} min, {p.get('coverage_pct')}% planned coverage, {p.get('gap_count')} gap(s)."
    )
    for n in s.get("notes", []):
        a.lines.append(f"• {n}")
    if m.report_id:
        a.lines.append(f"An intelligence report already exists: {a.cite('report', m.report_id, 'report')}.")
    else:
        a.proposed_actions.append(
            {
                "id": "generate_report",
                "label": f"Generate intelligence report for {m.id}",
                "method": "POST",
                "endpoint": "/api/reports",
                "body": {
                    "title": f"Post-mission report — {m.name}",
                    "area_id": m.area_id,
                    "period_start": (m.planned_start - timedelta(hours=24)).isoformat(),
                    "period_end": datetime.now(UTC).isoformat(),
                    "mission_ids": [m.id],
                },
                "confirmation_text": "Create a draft report from current records? An analyst must review and finalise it.",
            }
        )


def _h_submit(ctx: Context, a: Answer):
    m = ctx.mission
    if not m:
        a.insufficient_evidence = True
        a.lines.append("Select a mission first.")
        return
    a.cite("mission", m.id, m.name)
    if m.status != "Draft":
        a.lines.append(f"{m.id} is '{m.status}' — only Draft missions can be submitted.")
        return
    a.lines.append(
        f"{m.id} is a Draft. Submitting sends it to an authorised reviewer; I will not change its status "
        "without your confirmation."
    )
    a.proposed_actions.append(
        {
            "id": "submit_mission",
            "label": f"Submit {m.id} for review",
            "method": "POST",
            "endpoint": f"/api/missions/{m.id}/transition",
            "body": {"action": "submit", "note": ""},
            "confirmation_text": f"Submit {m.id} for human review?",
        }
    )


def _h_help(ctx: Context, a: Answer):
    a.lines.append("I answer only from records in this application and cite their IDs. Try:")
    for ex in [
        "Summarize the observations from this inspection.",
        "Which sections of the facility have not been observed?",
        "Compare these route options.",
        "What assumptions were used in the battery estimate?",
        "Which weather inputs are missing?",
        "Prepare a preflight safety checklist.",
        "Summarize unresolved reports for the selected area.",
        "Generate a post-mission report.",
    ]:
        a.lines.append(f"• {ex}")
    a.notes.append("I cannot control aircraft, change records without confirmation, or identify or track people.")


HANDLERS = {
    "summarize_observations": _h_summarize,
    "unobserved_sections": _h_unobserved,
    "compare_routes": _h_compare_routes,
    "battery_assumptions": _h_battery,
    "missing_weather": _h_weather,
    "preflight_checklist": _h_checklist,
    "unresolved_reports": _h_unresolved,
    "post_mission_report": _h_post_mission,
    "submit_mission": _h_submit,
    "help": _h_help,
}

REFUSAL = re.compile(
    r"\b(target|track|follow|identify|locate|find|tail)\s+(\w+\s+){0,2}"
    r"(person|people|persons|individuals?|someone|man|woman|men|women|workers?|intruders?|protesters?|crowds?)\b"
    r"|\b(facial|face)[\s-]?recognition|\blicen[cs]e[\s-]?plates?\b"
    r"|\bweapons?\b|\bstrike\b|\battack\b|\bengage\b|\bkill\b",
    re.I,
)


# ----------------------------------------------------------------------------- optional LLM layer


class LLMProvider(Protocol):
    name: str

    def complete_json(self, system: str, user: str) -> dict: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str, timeout: float):
        self.api_key, self.model, self.timeout = api_key, model, timeout

    def complete_json(self, system: str, user: str) -> dict:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            timeout=self.timeout,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": self.model,
                "max_tokens": 1200,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return json.loads(text[text.find("{") : text.rfind("}") + 1])


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, api_key: str, model: str, base_url: str, timeout: float):
        self.api_key, self.model, self.base_url, self.timeout = api_key, model, base_url.rstrip("/"), timeout

    def complete_json(self, system: str, user: str) -> dict:
        r = httpx.post(
            f"{self.base_url}/chat/completions",
            timeout=self.timeout,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
        )
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"]["content"])


def get_provider() -> LLMProvider | None:
    s = get_settings()
    if s.llm_provider == "none" or not s.llm_api_key or not s.llm_model:
        return None
    if s.llm_provider == "anthropic":
        return AnthropicProvider(s.llm_api_key, s.llm_model, s.llm_timeout_s)
    if s.llm_provider == "openai_compatible" and s.llm_base_url:
        return OpenAICompatibleProvider(s.llm_api_key, s.llm_model, s.llm_base_url, s.llm_timeout_s)
    return None


LLM_SYSTEM = (
    "You rephrase a draft answer for drone-inspection operators. Use ONLY the facts in DRAFT and RECORDS. "
    "Cite record IDs in square brackets exactly as given. Never add facts, numbers or IDs. Keep model "
    "interpretations and unverified reports labelled as such. Respond as JSON: "
    '{"answer": "...", "citations": ["ID", ...]}'
)


def validate_llm(output: dict, allowed_ids: set[str]) -> tuple[bool, str]:
    if not isinstance(output, dict) or not isinstance(output.get("answer"), str):
        return False, "malformed output"
    cited = set(output.get("citations") or []) | set(re.findall(r"\[([A-Z]{2,5}-[A-Z0-9-]+)\]", output["answer"]))
    unknown = cited - allowed_ids
    if unknown:
        return False, f"cited unknown IDs {sorted(unknown)}"
    return True, "ok"


# ----------------------------------------------------------------------------- entry point


def answer(
    db: Session,
    user: User,
    message: str,
    mission_id: str | None,
    area_id: str | None,
    settings: dict,
    provider: LLMProvider | None = None,
    allow_llm: bool = False,
) -> dict:
    if REFUSAL.search(message):
        a = Answer(
            "out_of_scope",
            [
                "I can't help with identifying, tracking or targeting people, or with weapons or "
                "attacks. I support inspection, environmental monitoring, emergency-response "
                "support and protective monitoring of your own facilities."
            ],
        )
        return a.to_dict()
    ctx = Context(db, user, mission_id, area_id, settings)
    intent = classify(message)
    a = Answer(intent, [])
    HANDLERS[intent](ctx, a)
    result = a.to_dict()

    if allow_llm and provider is not None and intent != "help":
        allowed = {c["id"] for c in a.citations}
        try:
            out = provider.complete_json(
                LLM_SYSTEM, json.dumps({"question": message, "DRAFT": result["answer"], "RECORDS": a.citations})
            )
            ok, why = validate_llm(out, allowed)
            if ok:
                result["answer"] = out["answer"]
                result["provider"] = f"llm:{provider.name} (validated) + {RULES_VERSION}"
            else:
                result["notes"].append(f"Language-model output rejected ({why}); showing rules-based answer.")
        except Exception as exc:  # network/timeouts/parse errors -> deterministic fallback
            result["notes"].append(
                f"Language-model assistance unavailable ({type(exc).__name__}); rules-based answer shown."
            )
    return result


def verify_citations(db: Session, org_id: str, citations: list[dict]) -> list[dict]:
    """Drop any citation that does not resolve to a record in this organisation (defence in depth)."""
    from app.models import AircraftProfile as AP
    from app.models import IntelligenceReport

    models = {
        "observation": Observation,
        "event": Event,
        "mission": Mission,
        "area": MonitoredArea,
        "data_source": DataSource,
        "forecast": RiskForecast,
        "aircraft": AP,
        "report": IntelligenceReport,
    }
    out = []
    for c in citations:
        if c["type"] == "route":
            r = db.get(MissionRoute, c["id"])
            if r and db.get(Mission, r.mission_id).org_id == org_id:
                out.append(c)
            continue
        m = models.get(c["type"])
        obj = db.get(m, c["id"]) if m else None
        if obj is not None and getattr(obj, "org_id", None) == org_id:
            out.append(c)
    return out
