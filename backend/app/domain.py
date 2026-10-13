"""Shared vocabulary: categories, statuses, roles, permissions and default settings."""

from __future__ import annotations

import copy

SOURCE_TYPES = {
    "drone_telemetry": "Authorized drone telemetry",
    "aerial_imagery": "Aerial photographs and videos",
    "fixed_camera": "Fixed camera",
    "weather": "Weather observations",
    "geographic_dataset": "Geographic dataset",
    "environmental_sensor": "Environmental sensor",
    "human_report": "Human-submitted observations",
    "external_incident": "External incident reports",
}

OBSERVATION_CATEGORIES = {
    "infrastructure_damage": "Infrastructure appearance / visible damage",
    "construction_change": "Construction or structural change",
    "flooding": "Flooding and standing water",
    "fire_smoke": "Fire and smoke indicators",
    "vegetation_terrain": "Vegetation and terrain change",
    "blocked_access": "Blocked access route",
    "thermal_anomaly": "Thermal anomaly",
    "environmental_reading": "Environmental reading",
    "sensor_anomaly": "Sensor anomaly",
    "routine_inspection": "Routine inspection",
    "other": "Other visible change requiring human review",
}

CHANGE_CATEGORIES = {
    "infrastructure_damage": "Infrastructure appearance or visible damage",
    "construction_change": "Construction or structural change",
    "flooding": "Flooding and standing water",
    "fire_smoke": "Fire and smoke indicators",
    "vegetation_terrain": "Vegetation and terrain change",
    "blocked_access": "Blocked access route",
    "other": "Other visible change requiring human review",
}

INFORMATION_CLASSES = {
    "observed_fact": "Observed fact (direct sensor/visual record)",
    "model_interpretation": "Model-generated interpretation",
    "unverified_report": "Unverified report",
}

EVENT_STATUSES = ["New", "Under Review", "Verified", "Conflicting", "Dismissed", "Archived"]
OBSERVATION_STATUSES = EVENT_STATUSES

FINDING_STATUSES = ["pending_review", "accepted", "rejected", "needs_more_evidence"]
ALERT_STATUSES = ["open", "acknowledged", "escalated", "dismissed", "resolved"]

MISSION_OBJECTIVES = {
    "infrastructure_inspection": "Infrastructure inspection",
    "environmental_monitoring": "Environmental monitoring",
    "emergency_response": "Emergency-response support",
    "protective_monitoring": "Protective monitoring of the operator's own facility",
}

MISSION_STATUSES = [
    "Draft",
    "Awaiting Review",
    "Approved",
    "Simulated In Progress",
    "Completed",
    "Report Generated",
    "Cancelled",
]

# transition name -> (allowed from-statuses, to-status, required permission)
MISSION_TRANSITIONS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "submit": (("Draft",), "Awaiting Review", "mission:edit"),
    "approve": (("Awaiting Review",), "Approved", "mission:approve"),
    "reject": (("Awaiting Review",), "Draft", "mission:approve"),
    "revise": (("Awaiting Review", "Approved"), "Draft", "mission:edit"),
    "start_simulation": (("Approved",), "Simulated In Progress", "mission:simulate"),
    "complete": (("Simulated In Progress",), "Completed", "mission:simulate"),
    "cancel": (("Draft", "Awaiting Review", "Approved"), "Cancelled", "mission:edit"),
}

PERMISSIONS = {
    "dashboard:view": "View dashboards, map and records",
    "observation:create": "Create observations",
    "observation:review": "Review and verify observations, events and findings",
    "alert:manage": "Acknowledge, annotate, escalate or dismiss alerts",
    "source:manage": "Configure data sources and adapters",
    "mission:edit": "Create and edit mission plans",
    "mission:approve": "Approve or reject mission plans",
    "mission:simulate": "Run mission simulations",
    "imagery:upload": "Upload aerial imagery",
    "analysis:run": "Run image comparisons and forecasts",
    "report:create": "Create, edit and finalize intelligence reports",
    "report:export": "Export reports and event histories",
    "assistant:use": "Use the mission-support assistant",
    "settings:manage": "Change thresholds, retention and integration settings",
    "users:manage": "Manage users and roles",
    "audit:view": "View the audit log",
    "feedback:manage": "Triage customer feedback",
}

ROLES: dict[str, dict] = {
    "admin": {
        "name": "Administrator",
        "description": "Full access including users, settings and retention.",
        "permissions": list(PERMISSIONS),
    },
    "supervisor": {
        "name": "Supervisor",
        "description": "Approves mission plans; reviews findings; manages alerts.",
        "permissions": [
            "dashboard:view",
            "observation:create",
            "observation:review",
            "alert:manage",
            "mission:approve",
            "mission:simulate",
            "analysis:run",
            "report:create",
            "report:export",
            "assistant:use",
            "audit:view",
        ],
    },
    "analyst": {
        "name": "Intelligence Analyst",
        "description": "Reviews observations and findings; runs analysis; writes reports.",
        "permissions": [
            "dashboard:view",
            "observation:create",
            "observation:review",
            "alert:manage",
            "imagery:upload",
            "analysis:run",
            "report:create",
            "report:export",
            "assistant:use",
        ],
    },
    "operator": {
        "name": "Flight Operations",
        "description": "Plans and simulates missions; cannot approve their own plans.",
        "permissions": [
            "dashboard:view",
            "observation:create",
            "mission:edit",
            "mission:simulate",
            "imagery:upload",
            "assistant:use",
        ],
    },
    "viewer": {
        "name": "Viewer",
        "description": "Read-only access.",
        "permissions": ["dashboard:view"],
    },
}

DEFAULT_ORG_SETTINGS: dict = {
    "freshness": {"delayed_factor": 2.0, "stale_factor": 6.0, "historical_after_hours": 24, "live_max_lag_s": 300},
    "duplicates": {"time_window_min": 30, "distance_m": 150, "text_similarity": 0.45},
    "change_detection": {"diff_threshold": 28, "min_region_px": 180, "significant_change_pct": 1.0},
    "alerts": {
        "sensor_zscore": 3.0,
        "rainfall_rate_mm_h": 15.0,
        "forecast_alert_score": 50.0,
        "missing_observation_enabled": True,
    },
    "forecast": {"stale_input_hours": 6},
    "retention": {"telemetry_days": 30, "observations_days": 365, "audit_days": 730},
    "map": {"show_reference_tiles": False, "default_zoom": 15},
    "ai": {"allow_external_llm": False},
}


def merged_settings(stored: dict | None) -> dict:
    """Return defaults deep-merged with stored overrides."""
    result = copy.deepcopy(DEFAULT_ORG_SETTINGS)
    for section, values in (stored or {}).items():
        if isinstance(values, dict) and isinstance(result.get(section), dict):
            result[section].update(values)
        else:
            result[section] = values
    return result
