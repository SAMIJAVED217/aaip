from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serial
from app.api.deps import client_ip, current_user, require
from app.config import get_settings
from app.db import get_db
from app.domain import PERMISSIONS, ROLES
from app.errors import ApiError
from app.models import Organization, Role, User
from app.schemas import LoginRequest, Message, UserCreate, UserUpdate
from app.services import audit
from app.services.ratelimit import limiter
from app.services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth & organisation"])


def _me(user: User, db: Session) -> dict:
    s = get_settings()
    org = db.get(Organization, user.org_id)
    return {
        "user": serial.user(user),
        "permissions": sorted(user.permission_codes),
        "organization": {"id": org.id, "name": org.name, "is_demo": org.is_demo},
        "app": {
            "name": s.app_name,
            "short_name": s.app_short_name,
            "version": s.app_version,
            "environment": s.environment,
            "simulator_enabled": s.simulator_enabled,
            "llm_provider": s.llm_provider,
        },
    }


@router.post("/auth/login", summary="Sign in (sets an httpOnly session cookie)")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    ok, retry = limiter.check(f"login:{ip}:{body.email.lower()}", 10, 60)
    if not ok:
        raise ApiError(
            429,
            "rate_limited",
            f"Too many sign-in attempts; retry in {retry:.0f} s",
            headers={"Retry-After": str(int(retry) + 1)},
        )
    user = db.scalars(select(User).where(func.lower(User.email) == body.email.lower())).first()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect")
    token, expires = create_access_token(user.id, user.org_id)
    s = get_settings()
    response.set_cookie(
        s.cookie_name,
        token,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        max_age=s.access_token_minutes * 60,
        path="/",
    )
    user.last_login_at = datetime.now(UTC)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        summary="Signed in",
        ip=ip,
    )
    db.commit()
    return {**_me(user, db), "access_token": token, "token_type": "bearer", "expires_at": expires.isoformat()}


@router.post("/auth/logout", response_model=Message)
def logout(response: Response):
    response.delete_cookie(get_settings().cookie_name, path="/")
    return {"message": "Signed out"}


@router.get("/auth/me", summary="Current user, permissions and app info")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _me(user, db)


@router.get("/org")
def get_org(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.org_id)
    n_users = db.scalar(select(func.count()).select_from(User).where(User.org_id == org.id))
    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "is_demo": org.is_demo,
        "user_count": n_users,
        "created_at": serial.iso(org.created_at),
    }


@router.get("/org/roles", summary="Roles and permission matrix")
def roles(user: User = Depends(require("dashboard:view")), db: Session = Depends(get_db)):
    rs = db.scalars(select(Role)).all()
    return {
        "permissions": [{"code": c, "description": d} for c, d in PERMISSIONS.items()],
        "roles": [
            {
                "id": r.id,
                "name": r.name,
                "description": r.description,
                "permissions": sorted(p.code for p in r.permissions),
            }
            for r in sorted(rs, key=lambda r: list(ROLES).index(r.id) if r.id in ROLES else 99)
        ],
    }


@router.get("/org/users")
def list_users(user: User = Depends(require("users:manage")), db: Session = Depends(get_db)):
    return [serial.user(u) for u in db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.email))]


@router.post("/org/users", status_code=201)
def create_user(
    body: UserCreate, request: Request, user: User = Depends(require("users:manage")), db: Session = Depends(get_db)
):
    if db.scalars(select(User).where(func.lower(User.email) == body.email.lower())).first():
        raise ApiError(409, "conflict", "A user with this email already exists")
    u = User(
        org_id=user.org_id,
        email=body.email.lower(),
        full_name=body.full_name,
        role_id=body.role_id,
        password_hash=hash_password(body.password),
    )
    db.add(u)
    db.flush()
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="user.create",
        entity_type="user",
        entity_id=u.id,
        summary=f"Created user {u.email} with role {u.role_id}",
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(u)
    return serial.user(u)


@router.patch("/org/users/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdate,
    request: Request,
    user: User = Depends(require("users:manage")),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if not u or u.org_id != user.org_id:
        raise ApiError(404, "not_found", "User not found")
    changes = body.model_dump(exclude_none=True)
    if u.id == user.id and (
        "role_id" in changes and changes["role_id"] != "admin" or changes.get("is_active") is False
    ):
        raise ApiError(400, "invalid_operation", "You cannot remove your own administrator access")
    before = {"role_id": u.role_id, "is_active": u.is_active, "full_name": u.full_name}
    for k, v in changes.items():
        setattr(u, k, v)
    audit.record(
        db,
        org_id=user.org_id,
        actor=user,
        action="user.update",
        entity_type="user",
        entity_id=u.id,
        summary=f"Updated user {u.email}",
        changes={"before": before, "after": changes},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(u)
    return serial.user(u)
