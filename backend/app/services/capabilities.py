"""OS & local compute capability detection for Universal Desktop and Web UI."""
from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

from app.config import settings
from app.services.runners import WslRunner, select_runner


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
    pixi_path = shutil.which("pixi")
    snakemake_path = shutil.which("snakemake")
    res_dir = Path(settings.resources_dir)
    ref_ok = (res_dir / "hg38" / "GRCh38.p14.genome.fa").exists()
    gnomad_ok = (res_dir / "hg38" / "af-only-gnomad.hg38.vcf.gz").exists()
    annovar_ok = (res_dir / "annovar" / "table_annovar.pl").exists()

    runner = select_runner()
    docker = _has_docker()
    wsl2 = isinstance(runner, WslRunner) and runner.wsl_available()
    local_compute = runner.is_available(settings.runner_mode) or docker
    mode = runner.compute_mode(docker)

    return {
        "os": platform.system().lower(),
        "arch": platform.machine(),
        "runner_mode": settings.runner_mode,
        "runner_backend": runner.name,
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
