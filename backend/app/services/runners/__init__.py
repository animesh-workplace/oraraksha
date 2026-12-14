"""Single OS dispatch point selecting NativeRunner, WslRunner, or RemoteRunner."""
from __future__ import annotations

import sys

from .base import RunnerBackend
from .native import NativeRunner
from .remote import RemoteRunner
from .wsl import WslRunner


def select_runner() -> RunnerBackend:
    if sys.platform.startswith("win"):
        return WslRunner()
    if sys.platform.startswith("linux"):
        return NativeRunner()
    return RemoteRunner()


__all__ = ["RunnerBackend", "NativeRunner", "WslRunner", "RemoteRunner", "select_runner"]
