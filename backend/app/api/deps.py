from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.domain import merged_settings
from app.errors import ApiError
from app.models import Organization, User
from app.services.ratelimit import limiter
from app.services.security import decode_access_token


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(get_settings().cookie_name)
    auth = request.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token:
        raise ApiError(401, "not_authenticated", "Sign in required")
    payload = decode_access_token(token)
    if not payload:
        raise ApiError(401, "invalid_session", "Session expired or invalid; sign in again")
    user = db.scalars(select(User).where(User.id == payload["sub"])).first()
    if not user or not user.is_active or user.org_id != payload.get("org"):
        raise ApiError(401, "invalid_session", "Account unavailable")
    return user


def require(permission: str) -> Callable[..., User]:
    def dep(user: User = Depends(current_user)) -> User:
        if permission not in user.permission_codes:
            raise ApiError(403, "forbidden", f"Your role ({user.role.name}) lacks permission '{permission}'")
        return user

    dep.__name__ = f"require_{permission.replace(':', '_')}"
    return dep


def org_settings(db: Session, user: User) -> dict:
    org = db.get(Organization, user.org_id)
    return merged_settings(org.settings if org else {})


def owned(db: Session, model, obj_id: str, user: User, label: str | None = None):
    """Fetch a tenant-owned row or raise 404 (never reveal other organisations' records)."""
    obj = db.get(model, obj_id)
    if obj is None or getattr(obj, "org_id", None) != user.org_id:
        raise ApiError(404, "not_found", f"{label or model.__name__} '{obj_id}' not found")
    return obj


def picture_response(request: Request, tag: str, load: Callable[[], bytes], media_type: str) -> Response:
    """Send a picture that the browser may keep but must re-check, so replaced pictures and
    another organisation's pictures are never shown from its cache."""
    etag = f'"{tag}"'
    headers = {"Cache-Control": "private, no-cache", "ETag": etag, "X-Content-Type-Options": "nosniff"}
    if request.headers.get("if-none-match", "").removeprefix("W/") == etag:
        return Response(status_code=304, headers=headers)
    return Response(load(), media_type=media_type, headers=headers)


def rate_limit(key_fn: Callable[[Request, User | None], str], limit: int, window_s: float):
    def check(request: Request, user: User | None = None) -> None:
        ok, retry = limiter.check(key_fn(request, user), limit, window_s)
        if not ok:
            raise ApiError(
                429,
                "rate_limited",
                f"Too many requests; retry in {retry:.0f} s",
                headers={"Retry-After": str(int(retry) + 1)},
            )

    return check


def paginate(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, 200)), max(0, offset)
