"""FastAPI authentication and authorization dependencies."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, WebSocket, status
from sqlalchemy.orm import Session

from app.auth.security import decode_access_token
from app.config import settings
from app.db.models import User
from app.db.session import get_db

DbDep = Annotated[Session, Depends(get_db)]


@dataclass
class AuthPrincipal:
    id: int
    username: str
    role: str
    is_admin: bool


def _extract_token(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(settings.cookie_name)


def _extract_ws_token(websocket: WebSocket) -> str | None:
    auth = websocket.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return websocket.cookies.get(settings.cookie_name) or websocket.query_params.get("token")


def _get_or_create_local_principal(db: Session) -> AuthPrincipal:
    user = db.query(User).filter(User.username == "local").first()
    if user is None:
        user = User(username="local", password_hash="standalone-no-login", role="admin", is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
    return AuthPrincipal(id=user.id, username=user.username, role=user.role, is_admin=True)


def resolve_principal(db: Session, token: str | None) -> AuthPrincipal:
    if settings.auth_disabled:
        return _get_or_create_local_principal(db)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = decode_access_token(token)
        sub = payload.get("sub")
        role = payload.get("role", "researcher")
        username = payload.get("username", "")
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session") from exc

    if role == "admin" and sub == "env-admin":
        return AuthPrincipal(id=0, username=username or settings.admin_username, role="admin", is_admin=True)

    if not isinstance(sub, (str, int)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid subject")
    try:
        uid = int(sub)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid subject") from exc

    user = db.get(User, uid)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account pending administrator approval")
    return AuthPrincipal(id=user.id, username=user.username, role=user.role, is_admin=(user.role == "admin"))


def get_current_principal(request: Request, db: DbDep) -> AuthPrincipal:
    return resolve_principal(db, _extract_token(request))


def authenticate_websocket(websocket: WebSocket, db: Session) -> AuthPrincipal | None:
    try:
        return resolve_principal(db, _extract_ws_token(websocket))
    except HTTPException:
        return None


def require_admin(principal: Annotated[AuthPrincipal, Depends(get_current_principal)]) -> AuthPrincipal:
    if not principal.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator role required")
    return principal


CurrentUserDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
AdminUserDep = Annotated[AuthPrincipal, Depends(require_admin)]
