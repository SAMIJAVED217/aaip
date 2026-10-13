from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(
    db: Session,
    *,
    org_id: str,
    actor: User | None,
    action: str,
    entity_type: str,
    entity_id: str | None,
    summary: str,
    changes: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    """Append an audit record. Caller commits (so the record shares the change's transaction)."""
    entry = AuditLog(
        org_id=org_id,
        actor_id=actor.id if actor else None,
        actor_label=f"{actor.full_name} <{actor.email}>" if actor else "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary[:500],
        changes=_safe(changes or {}),
        ip_address=ip,
    )
    db.add(entry)
    return entry


_REDACT = {"password", "password_hash", "token", "secret", "api_key", "llm_api_key"}


def _safe(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: ("[redacted]" if k.lower() in _REDACT else _safe(v)) for k, v in data.items()}
    if isinstance(data, list):
        return [_safe(v) for v in data]
    if hasattr(data, "isoformat"):
        return data.isoformat()
    return data
