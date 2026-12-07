"""System capability & Celery worker probe endpoints for Desktop and Web UIs."""
from __future__ import annotations

from fastapi import APIRouter

from app.config import settings
from app.services.capabilities import detect_capabilities

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/capabilities")
def capabilities() -> dict[str, object]:
    return detect_capabilities()


@router.get("/worker-status")
def worker_status() -> dict[str, object]:
    if settings.runner_mode != "celery":
        return {"mode": "local", "online": True, "workers": ["local-runner"]}
    try:
        from app.worker.celery_app import celery_app

        insp = celery_app.control.inspect(timeout=1.2)
        ping = insp.ping() or {}
        workers = sorted(ping.keys())
        return {"mode": "celery", "online": len(workers) > 0, "workers": workers}
    except Exception as exc:
        return {"mode": "celery", "online": False, "workers": [], "error": str(exc)}
