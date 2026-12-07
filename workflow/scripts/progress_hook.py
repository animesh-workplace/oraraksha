"""Structured JSON progress line emitter for Snakemake rule wrappers."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone


def emit_event(stage: str, sample: str, rule: str, state: str, message: str = "") -> None:
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "sample": sample,
        "rule": rule,
        "state": state,
        "message": message,
    }
    print(f"ORARAKSHA_EVENT {json.dumps(payload)}", file=sys.stderr, flush=True)
