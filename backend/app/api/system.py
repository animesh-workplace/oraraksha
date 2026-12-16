"""System capability, resource usage, & Celery worker probe endpoints for Desktop and Web UIs."""
from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi import APIRouter

from app.config import settings
from app.services.capabilities import detect_capabilities

router = APIRouter(prefix="/system", tags=["system"])

_prev_cpu: tuple[int, int] | None = None


def _read_proc_cpu() -> tuple[int, int] | None:
    try:
        line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
    except OSError:
        return None
    parts = line.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    vals = [int(x) for x in parts[1:]]
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    total = sum(vals)
    return total - idle, total


def _read_meminfo() -> tuple[float, float, float]:
    total_kb = 0
    avail_kb = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total_kb = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                avail_kb = int(line.split()[1])
            if total_kb and avail_kb:
                break
    except (OSError, ValueError, IndexError):
        return 0.0, 0.0, 0.0
    if total_kb <= 0:
        return 0.0, 0.0, 0.0
    used_kb = max(0, total_kb - avail_kb)
    gb = 1024.0 * 1024.0
    return (
        round(used_kb / gb, 2),
        round(total_kb / gb, 2),
        round((used_kb / total_kb) * 100.0, 1),
    )


@router.get("/resources")
def system_resources() -> dict[str, float | int]:
    """Return lightweight live CPU and RAM usage from /proc."""
    global _prev_cpu
    cur = _read_proc_cpu()
    cpu_pct = 0.0
    if cur is not None:
        if _prev_cpu is None:
            _prev_cpu = cur
            time.sleep(0.05)
            cur = _read_proc_cpu() or cur
        d_busy = cur[0] - _prev_cpu[0]
        d_total = cur[1] - _prev_cpu[1]
        _prev_cpu = cur
        if d_total > 0:
            cpu_pct = round(max(0.0, min(100.0, (d_busy / d_total) * 100.0)), 1)

    mem_used_gb, mem_total_gb, mem_pct = _read_meminfo()
    return {
        "cpu_pct": cpu_pct,
        "cpu_cores": os.cpu_count() or 1,
        "mem_used_gb": mem_used_gb,
        "mem_total_gb": mem_total_gb,
        "mem_pct": mem_pct,
    }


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
