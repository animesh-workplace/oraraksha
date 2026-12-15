"""Runner backend protocol for cross-platform Snakemake & capability dispatch."""
from __future__ import annotations

import os
import signal
from pathlib import Path
from typing import Protocol


class RunnerBackend(Protocol):
    name: str

    def is_available(self, runner_mode: str) -> bool: ...

    def compute_mode(self, has_docker: bool) -> str: ...

    def wrap_snakemake_command(self, snakemake_args: list[str], workflow_dir: Path) -> list[str]: ...

    def to_container_path(self, host_path: str) -> str: ...

    def stop_process(self, pid: int, project_dir: str) -> None: ...


def pid_matches_project(pid: int, project_dir: str) -> bool:
    """Verify PID still belongs to a Snakemake run for project_dir before signaling (PID-reuse guard)."""
    cmdline_file = Path(f"/proc/{pid}/cmdline")
    if cmdline_file.exists():
        try:
            cmdline = cmdline_file.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
        except OSError:
            return False
        return "snakemake" in cmdline or (bool(project_dir) and project_dir in cmdline)
    # Non-Linux POSIX (e.g. macOS without /proc): check liveness via signal 0
    if os.name == "posix":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    return True


def kill_posix_process_group(pid: int, project_dir: str) -> None:
    if not pid_matches_project(pid, project_dir):
        return
    try:
        if os.name == "posix":
            os.killpg(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
