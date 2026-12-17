"""Cross-OS platform parity tests (Linux, Windows, macOS)."""
from __future__ import annotations

import os
import sys
from pathlib import Path, PureWindowsPath

import pytest

from app.config import settings
from app.services.capabilities import detect_capabilities
from app.services.runner import build_snakemake_command
from app.services.runners import NativeRunner, RemoteRunner, WslRunner, select_runner
from app.services.runners.base import pid_matches_project
from app.services.storage import sanitize_filename


def test_01_select_runner_per_os(monkeypatch: pytest.MonkeyPatch) -> None:
    # Verify actual host OS dispatch
    host_runner = select_runner()
    if sys.platform.startswith("win"):
        assert isinstance(host_runner, WslRunner)
    elif sys.platform.startswith("linux"):
        assert isinstance(host_runner, NativeRunner)
    else:
        assert isinstance(host_runner, RemoteRunner)

    # Verify all three OS branches deterministically
    monkeypatch.setattr(sys, "platform", "win32")
    assert isinstance(select_runner(), WslRunner)

    monkeypatch.setattr(sys, "platform", "linux")
    assert isinstance(select_runner(), NativeRunner)

    monkeypatch.setattr(sys, "platform", "darwin")
    assert isinstance(select_runner(), RemoteRunner)


def test_02_snakemake_command_and_wsl_path_translation(monkeypatch: pytest.MonkeyPatch) -> None:
    cmd = build_snakemake_command(
        project_dir="/tmp/oraraksha/p1",
        analysis_mode="somatic_paired",
        project_name="p1",
        bed_file="target.bed",
        mode="fresh",
    )
    assert isinstance(cmd, list) and len(cmd) > 0
    assert any("--snakefile" in str(a) for a in cmd)

    # Verify WslRunner translates Windows paths cleanly with no bare `C:\` leaking into WSL args
    wsl = WslRunner()
    monkeypatch.setattr(
        wsl,
        "to_container_path",
        lambda p: "/mnt/c/" + p[3:].replace("\\", "/") if len(p) > 2 and p[1:3] == ":\\" else p,
    )
    win_args = [
        "snakemake",
        "--snakefile",
        r"C:\OraRaksha\workflow\Snakefile",
        "--profile",
        r"C:\OraRaksha\workflow\config\profiles\local",
        "--directory",
        r"C:\Users\tester\proj1",
        "--config",
        r"project_dir=C:\Users\tester\proj1",
        r"resources_dir=C:\OraRaksha\resources",
        r"bed_file=C:\Users\tester\proj1\target.bed",
    ]
    translated = wsl._translate_snakemake_args(win_args)
    joined = " ".join(translated)
    assert "C:\\" not in joined, f"Bare Windows path leaked into WSL args: {joined}"
    assert "/mnt/c/OraRaksha/workflow/Snakefile" in translated
    assert "project_dir=/mnt/c/Users/tester/proj1" in translated
    assert "resources_dir=/mnt/c/OraRaksha/resources" in translated
    assert "bed_file=/mnt/c/Users/tester/proj1/target.bed" in translated


def test_03_pid_matches_project_never_raises(tmp_path: Path) -> None:
    # Must never raise on any OS for live PID, dead PID, negative PID, or missing dir
    for pid in (os.getpid(), 999_999_999, 0, -1):
        res = pid_matches_project(pid, str(tmp_path))
        assert isinstance(res, bool)


def test_04_sanitize_filename_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\evil.dll") == "evil.dll"
    assert sanitize_filename("C:\\Users\\admin\\..\\..\\secret.fastq.gz") == "secret.fastq.gz"
    assert sanitize_filename("/abs/path/to/sample_R1.fastq.gz") == "sample_R1.fastq.gz"

    if sys.platform.startswith("win"):
        win_path = str(PureWindowsPath("C:\\") / "temp" / ".." / "nested" / "sample.fastq.gz")
        assert sanitize_filename(win_path) == "sample.fastq.gz"


def test_05_detect_capabilities_runs() -> None:
    caps = detect_capabilities()
    assert isinstance(caps, dict)
    assert len(caps) > 0


def test_06_settings_paths_resolve_per_os() -> None:
    proj_dir = settings.resolved_projects_dir()
    assert isinstance(proj_dir, Path)
    assert proj_dir.is_absolute() or str(proj_dir) != ""
