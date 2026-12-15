"""Windows WSL2 runner (owns wslpath translation and wsl.exe command wrapping)."""
from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

_PATH_FLAGS = frozenset({"--snakefile", "--profile", "--directory"})
_PATH_CONFIG_KEYS = ("project_dir=", "resources_dir=", "bed_file=")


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
            logger.warning(
                "wslpath failed for %r (rc=%s): %s",
                host_path,
                res.returncode,
                res.stderr.strip(),
            )
        except Exception as exc:
            logger.warning("wslpath error for %r: %s", host_path, exc)
        return host_path

    def _translate_snakemake_args(self, snakemake_args: list[str]) -> list[str]:
        translated: list[str] = []
        translate_next = False
        for arg in snakemake_args:
            if translate_next:
                translated.append(self.to_container_path(arg))
                translate_next = False
                continue
            if arg in _PATH_FLAGS:
                translated.append(arg)
                translate_next = True
                continue
            matched_key = next((k for k in _PATH_CONFIG_KEYS if arg.startswith(k)), None)
            if matched_key is not None:
                val = arg[len(matched_key) :]
                if val:
                    translated.append(f"{matched_key}{self.to_container_path(val)}")
                else:
                    translated.append(arg)
                continue
            translated.append(arg)
        return translated

    def wrap_snakemake_command(self, snakemake_args: list[str], workflow_dir: Path) -> list[str]:
        if shutil.which("snakemake"):
            return snakemake_args
        wsl = _find_wsl()
        if wsl:
            manifest = self.to_container_path(str(workflow_dir / "pixi.toml"))
            translated_args = self._translate_snakemake_args(snakemake_args)
            joined = " ".join(shlex.quote(a) for a in translated_args)
            return [wsl, "bash", "-lc", f"pixi run --manifest-path {shlex.quote(manifest)} {joined}"]
        pixi_bin = shutil.which("pixi")
        if pixi_bin:
            return [pixi_bin, "run", "--manifest-path", str(workflow_dir / "pixi.toml"), *snakemake_args]
        return snakemake_args

    def stop_process(self, pid: int, project_dir: str) -> None:
        wsl = _find_wsl()
        if wsl and project_dir:
            wsl_dir = self.to_container_path(project_dir)
            try:
                subprocess.run(
                    [wsl, "pkill", "-TERM", "-f", wsl_dir],
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
            except Exception as exc:
                logger.warning("Failed to stop WSL processes for %r: %s", project_dir, exc)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
