"""Authentication endpoints with HttpOnly cookie + Bearer token support."""
from __future__ import annotations

from typing import Literal, cast

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth.deps import CurrentUserDep, DbDep
from app.auth.security import create_access_token, hash_password, verify_password
from app.config import settings
from app.db.models import User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserSummary

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite=cast(Literal["lax", "strict", "none"], settings.cookie_samesite),
        secure=settings.cookie_secure,
        path=settings.resolved_cookie_path(),
        max_age=settings.access_token_expire_minutes * 60,
    )


@router.post("/register", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: DbDep) -> UserSummary:
    if payload.username.lower() == settings.admin_username.lower():
        raise HTTPException(status_code=400, detail="This user id is reserved")
    exists = db.execute(select(User).where(func.lower(User.username) == payload.username.lower())).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=409, detail="This user id is already taken")

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role="researcher",
        is_active=not settings.require_admin_approval,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This user id is already taken") from exc
    db.refresh(user)
    return UserSummary.model_validate(user)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: DbDep) -> AuthResponse:
    if (
        payload.username.lower() == settings.admin_username.lower()
        and settings.admin_password_hash
        and verify_password(payload.password, settings.admin_password_hash)
    ):
        token = create_access_token("env-admin", settings.admin_username, "admin")
        _set_auth_cookie(response, token)
        return AuthResponse(
            user=UserSummary(id=0, username=settings.admin_username, role="admin", is_active=True),
            access_token=token,
        )

    user = db.execute(select(User).where(User.username == payload.username)).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account pending administrator approval")

    token = create_access_token(user.id, user.username, user.role)
    _set_auth_cookie(response, token)
    return AuthResponse(user=UserSummary.model_validate(user), access_token=token)


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=settings.cookie_name, path=settings.resolved_cookie_path())
    return {"status": "logged_out"}


@router.get("/me", response_model=UserSummary)
def me(principal: CurrentUserDep, db: DbDep) -> UserSummary:
    if principal.id == 0:
        return UserSummary(id=0, username=principal.username, role="admin", is_active=True)
    user = db.get(User, principal.id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return UserSummary.model_validate(user)
