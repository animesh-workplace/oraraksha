"""Remote / fallback runner (macOS host or remote-only desktop)."""
from __future__ import annotations

import shutil
from pathlib import Path

from app.services.runners.base import kill_posix_process_group


class RemoteRunner:
    name = "remote"

    def is_available(self, runner_mode: str) -> bool:
        return bool(shutil.which("snakemake") or shutil.which("pixi"))

    def compute_mode(self, has_docker: bool) -> str:
        return "docker_local" if has_docker else "remote_only"

    def wrap_snakemake_command(self, snakemake_args: list[str], workflow_dir: Path) -> list[str]:
        if shutil.which("snakemake"):
            return snakemake_args
        pixi_bin = shutil.which("pixi")
        if pixi_bin:
            return [pixi_bin, "run", "--manifest-path", str(workflow_dir / "pixi.toml"), *snakemake_args]
        return snakemake_args

    def to_container_path(self, host_path: str) -> str:
        return host_path

    def stop_process(self, pid: int, project_dir: str) -> None:
        kill_posix_process_group(pid, project_dir)
