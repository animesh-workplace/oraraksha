"""Health check endpoints."""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.auth.deps import DbDep

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: DbDep) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "service": "oraraksha-api"}
