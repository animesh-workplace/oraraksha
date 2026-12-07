"""OS & local compute capability detection for Universal Desktop and Web UI."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

from app.config import settings


def _has_wsl2() -> bool:
    if platform.system().lower() != "windows":
        return False
    wsl = shutil.which("wsl") or shutil.which("wsl.exe")
    if not wsl:
        return False
    try:
        res = subprocess.run([wsl, "--status"], capture_output=True, text=True, timeout=3, check=False)
        return res.returncode == 0
    except Exception:
        return False


def _has_docker() -> bool:
    docker = shutil.which("docker")
    if not docker:
        return False
    try:
        res = subprocess.run([docker, "info"], capture_output=True, text=True, timeout=3, check=False)
        return res.returncode == 0
    except Exception:
        return False


def detect_capabilities() -> dict[str, object]:
    os_name = platform.system().lower()
    pixi_path = shutil.which("pixi")
    snakemake_path = shutil.which("snakemake")
    res_dir = Path(settings.resources_dir)
    ref_ok = (res_dir / "hg38" / "GRCh38.p14.genome.fa").exists()
    gnomad_ok = (res_dir / "hg38" / "af-only-gnomad.hg38.vcf.gz").exists()
    annovar_ok = (res_dir / "annovar" / "table_annovar.pl").exists()

    wsl2 = _has_wsl2()
    docker = _has_docker()
    if os_name == "linux":
        local_compute = bool(pixi_path or snakemake_path or settings.runner_mode == "celery")
        mode = "native_linux"
    elif os_name == "windows":
        local_compute = bool(wsl2 or docker)
        mode = "windows_wsl2" if wsl2 else ("windows_docker" if docker else "windows_remote_only")
    else:
        local_compute = bool(pixi_path or snakemake_path)
        mode = os_name

    return {
        "os": os_name,
        "arch": platform.machine(),
        "runner_mode": settings.runner_mode,
        "compute_mode": mode,
        "local_compute_available": local_compute,
        "wsl2_available": wsl2,
        "docker_available": docker,
        "pixi_available": bool(pixi_path),
        "snakemake_available": bool(snakemake_path),
        "resources": {
            "reference_genome": ref_ok,
            "gnomad_vcf": gnomad_ok,
            "annovar": annovar_ok,
            "mapinsights": (res_dir / "mapinsights" / "mapinsights").exists(),
        },
    }
