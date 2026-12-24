"""Mission planning, lifecycle, simulated execution, checklists and the assistant."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from shapely.geometry import shape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, org_settings, owned, require
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.domain import MISSION_OBJECTIVES, MISSION_TRANSITIONS
from app.errors import ApiError
from app.models import (
    AircraftProfile,
    AuditLog,
    DataSource,
    Mission,
    MissionConstraint,
    MissionRoute,
    MonitoredArea,
    User,
)
from app.schemas import (
    AssistantQuery,
    ChecklistUpdate,
    LabRequest,
    MissionCreate,
    MissionTransition,
    MissionUpdate,
    TeamPlanRequest,
)
from app.services import assistant, audit
from app.services.geo import to_geom
from app.services.missions import (
    CHECKLIST_BANNER,
    TransitionError,
    build_checklist,
    build_summary,
    check_transition,
    compute_routes,
    performance,
    plan_request,
    simulation_state,
    weather_for_planning,
)
from app.services.ratelimit import limiter
from app.services.solver_lab import run_lab
from app.services.team_plan import TeamPlanError, job_view, jobs, plan_team

router = APIRouter(prefix="/api", tags=["missions & assistant"])

CONSTRAINT_UNITS = {
    "max_flight_minutes": "min",
    "battery_reserve_pct": "%",
    "max_wind_mps": "m/s",
    "altitude_m": "m",
    "sidelap_pct": "%",
    "no_precipitation": "flag",
}


def _detail(db: Session, m: Mission, user: User) -> dict:
    settings = org_settings(db, user)
    route = db.get(MissionRoute, m.selected_route_id) if m.selected_route_id else None
    history = db.scalars(
        select(AuditLog)
        .where(AuditLog.org_id == m.org_id, AuditLog.entity_type == "mission", AuditLog.entity_id == m.id)
        .order_by(AuditLog.created_at)
    ).all()
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.org_id == m.org_id))}
    available = []
    for action, (froms, to, perm) in MISSION_TRANSITIONS.items():
        if m.status in froms:
            allowed = perm in user.permission_codes and not (action == "approve" and m.created_by == user.id)
            available.append(
                {
                    "action": action,
                    "to_status": to,
                    "allowed": allowed,
                    "reason": None
                    if allowed
                    else (
                        "Separation of duties: authors cannot approve their own plan"
                        if action == "approve" and m.created_by == user.id
                        else f"Requires permission {perm}"
                    ),
                }
            )
    return {
        **serial.mission(m, full=True),
        "area": serial.area(db.get(MonitoredArea, m.area_id)),
        "aircraft": serial.aircraft(db.get(AircraftProfile, m.aircraft_id)),
        "simulation": simulation_state(m, route),
        "weather_used": weather_for_planning(db, m.org_id, settings),
        "names": {
            "created_by": users.get(m.created_by),
            "reviewer": users.get(m.reviewer_id),
            "approved_by": users.get(m.approved_by),
        },
        "available_actions": available,
        "history": [
            {
                "action": h.action,
                "summary": h.summary,
                "actor": h.actor_label,
                "at": serial.iso(h.created_at),
                "changes": h.changes,
            }
            for h in history
        ],
        "disclaimer": "SIMULATION ONLY — estimates are not certified flight plans and nothing here controls an aircraft.",
    }


@router.get("/missions/meta")
def mission_meta(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    reviewers = [
        serial.user(u)
        for u in db.scalars(select(User).where(User.org_id == user.org_id, User.is_active))
        if "mission:approve" in u.permission_codes
    ]
    return {
        "objective_types": MISSION_OBJECTIVES,
        "transitions": {k: {"from": v[0], "to": v[1], "permission": v[2]} for k, v in MISSION_TRANSITIONS.items()},
        "reviewers": reviewers,
        "checklist_banner": CHECKLIST_BANNER,
    }


@router.get("/missions")
def list_missions(
    status: list[str] | None = Query(None),
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    q = select(Mission).where(Mission.org_id == user.org_id)
    if status:
        q = q.where(Mission.status.in_(status))
    out = []
    for m in db.scalars(q.order_by(Mission.created_at.desc())):
        route = db.get(MissionRoute, m.selected_route_id) if m.selected_route_id else None
        out.append({**serial.mission(m), "simulation": simulation_state(m, route)})
    return out


@router.get("/missions/{mission_id}")
def get_mission(mission_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    return _detail(db, owned(db, Mission, mission_id, user, "Mission"), user)


def _apply_constraints(m: Mission, c) -> None:
    existing = {x.kind: x for x in m.constraints}
    for kind, value in c.model_dump().items():
        v = float(value) if not isinstance(value, bool) else (1.0 if value else 0.0)
        if kind in existing:
            existing[kind].value = v
        else:
            m.constraints.append(MissionConstraint(kind=kind, value=v, unit=CONSTRAINT_UNITS.get(kind, "")))


@router.post("/missions", status_code=201, summary="Create a Draft mission and run the planning simulator")
def create_mission(
    body: MissionCreate, request: Request, user: User = Depends(require("mission:edit")), db: Session = Depends(get_db)
):
    area = owned(db, MonitoredArea, body.area_id, user, "Area")
    if area.kind != "monitored":
        raise ApiError(422, "validation_error", "Missions must target a monitored area, not a restricted zone")
    ac = owned(db, AircraftProfile, body.aircraft_id, user, "Aircraft")
    if body.data_source_id:
        owned(db, DataSource, body.data_source_id, user, "Data source")
    if body.reviewer_id:
        rv = owned(db, User, body.reviewer_id, user, "Reviewer")
        if "mission:approve" not in rv.permission_codes or rv.id == user.id:
            raise ApiError(422, "validation_error", "Reviewer must be another user with approval permission")
    aoi = None
    if body.custom_aoi:
        poly = shape(body.custom_aoi.model_dump())
        if not poly.is_valid:
            raise ApiError(422, "validation_error", "Custom area polygon is invalid")
        aoi = to_geom(poly)
    if body.constraints.max_flight_minutes > ac.max_flight_time_min:
        raise ApiError(
            422,
            "validation_error",
            f"Max flight time {body.constraints.max_flight_minutes:.0f} min exceeds {ac.callsign} "
            f"endurance ({ac.max_flight_time_min:.0f} min)",
            details=[{"field": "constraints.max_flight_minutes", "message": "exceeds aircraft endurance"}],
        )
    m = Mission(
        org_id=user.org_id,
        name=body.name,
        description=body.description,
        objective_type=body.objective_type,
        objective=body.objective,
        area_id=area.id,
        custom_aoi=aoi,
        planned_start=body.planned_start,
        data_source_id=body.data_source_id or ac.telemetry_source_id,
        aircraft_id=ac.id,
        required_coverage_pct=body.required_coverage_pct,
        status="Draft",
        created_by=user.id,
        reviewer_id=body.reviewer_id,
    )
    db.add(m)
    db.flush()
    _apply_constraints(m, body.constraints)
    db.flush()
    settings = org_settings(db, user)
    compute_routes(db, m, settings)
    m.checklist = build_checklist(db, m, settings)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.create",
        entity_type="mission",
        entity_id=m.id,
        summary=f"Created mission {m.id}: {m.name}",
        changes={"routes": len(m.routes)},
        ip=client_ip(request),
    )
    db.commit()
    return _detail(db, m, user)


@router.patch("/missions/{mission_id}")
def update_mission(
    mission_id: str,
    body: MissionUpdate,
    request: Request,
    user: User = Depends(require("mission:edit")),
    db: Session = Depends(get_db),
):
    m = owned(db, Mission, mission_id, user, "Mission")
    if m.status != "Draft":
        raise ApiError(409, "invalid_state", f"Only Draft missions can be edited (current: {m.status}). Use 'revise'.")
    changes = body.model_dump(exclude_none=True)
    if body.aircraft_id:
        owned(db, AircraftProfile, body.aircraft_id, user, "Aircraft")
    if body.reviewer_id:
        rv = owned(db, User, body.reviewer_id, user, "Reviewer")
        if "mission:approve" not in rv.permission_codes:
            raise ApiError(422, "validation_error", "Reviewer must have approval permission")
    for k in (
        "name",
        "description",
        "objective",
        "planned_start",
        "aircraft_id",
        "required_coverage_pct",
        "reviewer_id",
    ):
        if k in changes:
            setattr(m, k, changes[k])
    if body.constraints:
        _apply_constraints(m, body.constraints)
    db.flush()
    settings = org_settings(db, user)
    compute_routes(db, m, settings)
    m.checklist = build_checklist(db, m, settings)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.update",
        entity_type="mission",
        entity_id=m.id,
        summary=f"Edited mission {m.id}; routes recomputed",
        changes=changes,
        ip=client_ip(request),
    )
    db.commit()
    return _detail(db, m, user)


@router.post("/missions/{mission_id}/routes/compute")
def recompute(
    mission_id: str, request: Request, user: User = Depends(require("mission:edit")), db: Session = Depends(get_db)
):
    m = owned(db, Mission, mission_id, user, "Mission")
    if m.status != "Draft":
        raise ApiError(409, "invalid_state", "Routes can only be recomputed for Draft missions")
    compute_routes(db, m, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.routes_compute",
        entity_type="mission",
        entity_id=m.id,
        summary=f"Recomputed {len(m.routes)} candidate routes",
        ip=client_ip(request),
    )
    db.commit()
    return _detail(db, m, user)


@router.post("/missions/{mission_id}/routes/{route_id}/select")
def select_route(
    mission_id: str,
    route_id: str,
    request: Request,
    user: User = Depends(require("mission:edit")),
    db: Session = Depends(get_db),
):
    m = owned(db, Mission, mission_id, user, "Mission")
    if m.status != "Draft":
        raise ApiError(409, "invalid_state", "Route selection is only possible in Draft")
    r = db.get(MissionRoute, route_id)
    if not r or r.mission_id != m.id:
        raise ApiError(404, "not_found", "Route not found for this mission")
    if not r.feasible:
        raise ApiError(
            422, "infeasible_route", "This route fails one or more hard checks: " + "; ".join(r.warnings[:3])
        )
    m.selected_route_id = r.id
    m.checklist = build_checklist(db, m, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.route_select",
        entity_type="mission",
        entity_id=m.id,
        summary=f"Selected route {r.name} ({r.id})",
        ip=client_ip(request),
    )
    db.commit()
    return _detail(db, m, user)


@router.post(
    "/missions/{mission_id}/team-plan", status_code=202, summary="Plan the mission for 2-6 drones (ILP + SIPP), live"
)
def start_team_plan(
    mission_id: str,
    body: TeamPlanRequest,
    request: Request,
    user: User = Depends(require("mission:edit")),
    db: Session = Depends(get_db),
):
    m = owned(db, Mission, mission_id, user, "Mission")
    if m.status != "Draft":
        raise ApiError(409, "invalid_state", "Only Draft missions can be planned")
    if m.aircraft_id not in body.aircraft_ids:
        raise ApiError(422, "validation_error", "The team must include the mission's own aircraft")
    crafts = [owned(db, AircraftProfile, i, user, "Aircraft") for i in body.aircraft_ids]
    if len({c.callsign for c in crafts}) != len(crafts):
        raise ApiError(422, "validation_error", "Drones in one team need different callsigns")
    req = plan_request(db, m, org_settings(db, user))
    team = [(c.id, performance(c)) for c in crafts]
    ids = (m.id, user.id, client_ip(request), {r.id for r in m.routes if r.pattern != "team"})

    def work(emit):
        return save_team_plan(plan_team(req, team, emit), *ids)

    job = jobs.start(user.org_id, m.id, work)
    if job is None:
        raise ApiError(429, "rate_limited", "The solver is already working; try again when it has finished")
    return {"id": job.id}


def save_team_plan(out: dict, mission_id: str, user_id: str, ip: str, based_on: set[str]) -> dict:
    """Store a checked plan as a candidate route, unless the mission changed while the solver was working."""
    with SessionLocal() as db:
        m = db.get(Mission, mission_id, with_for_update=True)
        if not m or m.status != "Draft" or {r.id for r in m.routes if r.pattern != "team"} != based_on:
            raise TeamPlanError("The mission changed while the solver was working. Plan the team again.")
        user = db.get(User, user_id)
        old = [r for r in m.routes if r.pattern == "team"]
        was_selected = any(r.id == m.selected_route_id for r in old)
        for r in old:
            m.routes.remove(r)
        route = MissionRoute(mission_id=m.id, pattern="team", **{**out, "path": to_geom(out["path"])})
        m.routes.append(route)
        db.flush()
        if was_selected:
            rec = next((r for r in m.routes if r.recommended), None)
            m.selected_route_id = route.id if route.feasible else (rec.id if rec else None)
            m.checklist = build_checklist(db, m, org_settings(db, user))
        audit.record(
            db,
            org_id=m.org_id,
            actor=user,
            action="mission.team_plan",
            entity_type="mission",
            entity_id=m.id,
            summary=f"Planned {len(out['metrics']['team']['drones'])} drones together ({route.id})",
            ip=ip,
        )
        db.commit()
        return {"route_id": route.id, "feasible": route.feasible}


@router.get("/missions/{mission_id}/team-plan/{job_id}", summary="Live solver events since `after`")
def team_plan_progress(
    mission_id: str,
    job_id: str,
    after: int = Query(0, ge=0),
    user: User = Depends(require("mission:edit")),
    db: Session = Depends(get_db),
):
    owned(db, Mission, mission_id, user, "Mission")
    job = jobs.get(job_id, user.org_id, mission_id)
    if not job:
        raise ApiError(404, "not_found", "This solver run is no longer available")
    return job_view(job, after)


@router.post("/solver-lab", status_code=202, summary="Run the multi-vehicle solver on a generated test problem, live")
def start_lab(body: LabRequest, user: User = Depends(require("mission:edit"))):
    def work(emit):
        return run_lab(body, emit)

    job = jobs.start(user.org_id, "lab", work)
    if job is None:
        raise ApiError(429, "rate_limited", "The solver is already working; try again when it has finished")
    return {"id": job.id}


@router.get("/solver-lab/{job_id}")
def lab_progress(job_id: str, after: int = Query(0, ge=0), user: User = Depends(require("mission:edit"))):
    job = jobs.get(job_id, user.org_id, "lab")
    if not job:
        raise ApiError(404, "not_found", "This solver run is no longer available")
    return job_view(job, after)


@router.post(
    "/missions/{mission_id}/transition", summary="Lifecycle: submit/approve/reject/revise/start/complete/cancel"
)
def transition(
    mission_id: str,
    body: MissionTransition,
    request: Request,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    m = owned(db, Mission, mission_id, user, "Mission")
    try:
        to_status = check_transition(m, body.action, user)
    except TransitionError as exc:
        raise ApiError(409, "invalid_transition", str(exc)) from exc
    before = m.status
    now = datetime.now(UTC)
    route = db.get(MissionRoute, m.selected_route_id) if m.selected_route_id else None
    if body.action == "approve":
        m.approved_by, m.approved_at = user.id, now
    if body.action in ("reject", "revise"):
        m.approved_by, m.approved_at = None, None
    if body.action in ("approve", "reject"):
        m.review_note = body.note or None
    if body.action == "start_simulation":
        if not route or not route.feasible:
            raise ApiError(409, "invalid_transition", "Selected route is missing or infeasible")
        m.simulation = {
            "started_at": now.isoformat(),
            "speedup": 30.0,
            "duration_s": route.metrics["duration_min"] * 60,
            "route_id": route.id,
        }
    if body.action == "complete":
        st = simulation_state(m, route, now)
        if not st.get("finished"):
            raise ApiError(
                409,
                "invalid_transition",
                f"Simulation is {st.get('progress', 0) * 100:.0f}% complete; wait for it to finish",
            )
        m.simulation = {**m.simulation, "finished_at": now.isoformat()}
    m.status = to_status
    if body.action == "complete":
        m.summary = build_summary(db, m)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action=f"mission.{body.action}",
        entity_type="mission",
        entity_id=m.id,
        summary=f"{body.action.replace('_', ' ').title()} {m.id}: {before} → {to_status}",
        changes={"note": body.note},
        ip=client_ip(request),
    )
    db.commit()
    return _detail(db, m, user)


@router.put("/missions/{mission_id}/checklist", summary="Edit checklist items (template; requires operator validation)")
def update_checklist(
    mission_id: str,
    body: ChecklistUpdate,
    request: Request,
    user: User = Depends(require("dashboard:view")),
    db: Session = Depends(get_db),
):
    if not {"mission:edit", "mission:simulate"} & user.permission_codes:
        raise ApiError(403, "forbidden", "Requires mission:edit or mission:simulate")
    m = owned(db, Mission, mission_id, user, "Mission")
    if m.status in ("Cancelled", "Report Generated"):
        raise ApiError(409, "invalid_state", "Checklist is locked for this mission")
    m.checklist = {
        **(m.checklist or {}),
        "banner": CHECKLIST_BANNER,
        "sections": [s.model_dump() for s in body.sections],
        "edited_at": datetime.now(UTC).isoformat(),
        "edited_by": user.full_name,
    }
    checked = sum(1 for s in body.sections for i in s.items if i.checked)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.checklist_update",
        entity_type="mission",
        entity_id=m.id,
        summary=f"Checklist updated ({checked} items checked)",
        ip=client_ip(request),
    )
    db.commit()
    return m.checklist


@router.post("/missions/{mission_id}/checklist/regenerate")
def regenerate_checklist(
    mission_id: str, request: Request, user: User = Depends(require("mission:edit")), db: Session = Depends(get_db)
):
    m = owned(db, Mission, mission_id, user, "Mission")
    m.checklist = build_checklist(db, m, org_settings(db, user))
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="mission.checklist_regenerate",
        entity_type="mission",
        entity_id=m.id,
        summary="Checklist regenerated from current data",
        ip=client_ip(request),
    )
    db.commit()
    return m.checklist


@router.get("/missions/{mission_id}/simulation")
def simulation(mission_id: str, user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    m = owned(db, Mission, mission_id, user, "Mission")
    route = db.get(MissionRoute, m.selected_route_id) if m.selected_route_id else None
    return simulation_state(m, route)


# ----------------------------------------------------------------------------- assistant


@router.get("/assistant/status")
def assistant_status(user: User = Depends(require("assistant:use")), db: Session = Depends(get_db)):
    s = get_settings()
    settings = org_settings(db, user)
    provider = assistant.get_provider()
    return {
        "rules_engine": assistant.RULES_VERSION,
        "llm_provider": s.llm_provider,
        "llm_configured": provider is not None,
        "org_allows_external_llm": settings["ai"]["allow_external_llm"],
        "llm_active": provider is not None and settings["ai"]["allow_external_llm"],
        "requests_per_hour_limit": s.llm_max_requests_per_hour,
        "explanation": (
            "Answers are composed deterministically from your records with cited IDs. A language model "
            "is only used to rephrase when configured AND enabled for this organisation; its output is "
            "rejected if it cites anything not in the retrieved records."
        ),
    }


@router.post("/assistant/query", summary="Ask the evidence-linked mission-support assistant")
def assistant_query(
    body: AssistantQuery,
    request: Request,
    user: User = Depends(require("assistant:use")),
    db: Session = Depends(get_db),
):
    ok, retry = limiter.check(f"assistant:{user.id}", 30, 60)
    if not ok:
        raise ApiError(429, "rate_limited", f"Assistant rate limit reached; retry in {retry:.0f} s")
    if body.mission_id:
        owned(db, Mission, body.mission_id, user, "Mission")
    if body.area_id:
        owned(db, MonitoredArea, body.area_id, user, "Area")
    settings = org_settings(db, user)
    provider = assistant.get_provider()
    allow = settings["ai"]["allow_external_llm"] and provider is not None
    if allow:
        ok2, _ = limiter.check(f"llm:{user.id}", get_settings().llm_max_requests_per_hour, 3600)
        allow = ok2
    result = assistant.answer(db, user, body.message, body.mission_id, body.area_id, settings, provider, allow)
    result["citations"] = assistant.verify_citations(db, user.org_id, result["citations"])
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="assistant.query",
        entity_type="assistant",
        entity_id=None,
        summary=f"Assistant query ({result['intent']}) via {result['provider']}",
        changes={"citations": [c["id"] for c in result["citations"]]},
        ip=client_ip(request),
    )
    db.commit()
    return result


_ = func
