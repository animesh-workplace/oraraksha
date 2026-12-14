"""Windows WSL2 runner (owns wslpath translation and wsl.exe command wrapping)."""
from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path


def _find_wsl() -> str | None:
    return shutil.which("wsl") or shutil.which("wsl.exe")


class WslRunner:
    name = "wsl"

    def wsl_available(self) -> bool:
        wsl = _find_wsl()
        if not wsl:
            return False
        try:
            res = subprocess.run([wsl, "--status"], capture_output=True, text=True, timeout=3, check=False)
            return res.returncode == 0
        except Exception:
            return False

    def is_available(self, runner_mode: str) -> bool:
        return self.wsl_available()

    def compute_mode(self, has_docker: bool) -> str:
        if self.wsl_available():
            return "windows_wsl2"
        return "windows_docker" if has_docker else "windows_remote_only"

    def to_container_path(self, host_path: str) -> str:
        wsl = _find_wsl()
        if not wsl or not host_path:
            return host_path
        try:
            res = subprocess.run([wsl, "wslpath", "-u", host_path], capture_output=True, text=True, timeout=3, check=False)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
        return host_path

    def wrap_snakemake_command(self, snakemake_args: list[str], workflow_dir: Path) -> list[str]:
        if shutil.which("snakemake"):
            return snakemake_args
        wsl = _find_wsl()
        if wsl:
            manifest = self.to_container_path(str(workflow_dir / "pixi.toml"))
            joined = " ".join(shlex.quote(a) for a in snakemake_args)
            return [wsl, "bash", "-lc", f"pixi run --manifest-path {shlex.quote(manifest)} {joined}"]
        pixi_bin = shutil.which("pixi")
        if pixi_bin:
            return [pixi_bin, "run", "--manifest-path", str(workflow_dir / "pixi.toml"), *snakemake_args]
        return snakemake_args
