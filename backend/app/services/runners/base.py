"""Runner backend protocol for cross-platform Snakemake & capability dispatch."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class RunnerBackend(Protocol):
    name: str

    def is_available(self, runner_mode: str) -> bool: ...

    def compute_mode(self, has_docker: bool) -> str: ...

    def wrap_snakemake_command(self, snakemake_args: list[str], workflow_dir: Path) -> list[str]: ...

    def to_container_path(self, host_path: str) -> str: ...
