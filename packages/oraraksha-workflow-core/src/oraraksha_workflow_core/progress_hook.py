"""Structured JSON progress line emitter and canonical rule->stage mapping."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

STAGES_ORDER: list[str] = [
    "fastqc",
    "multiqc",
    "trimming",
    "alignment",
    "qc",
    "calling",
    "germline_calling",
    "annotation",
    "germline_annotation",
    "report",
]

RULE_TO_STAGE: dict[str, str] = {
    "fastqc": "fastqc",
    "multiqc": "multiqc",
    "trim_pe": "trimming",
    "bwa_align": "alignment",
    "mapinsights_qc": "qc",
    "mutect2_paired": "calling",
    "mutect2_tumoronly": "calling",
    "germline_calling": "calling",
    "germline_calling_parallel": "germline_calling",
    "annovar_annotate": "annotation",
    "annovar_annotate_germline": "germline_annotation",
    "filter_and_csv": "annotation",
    "filter_and_csv_germline": "germline_annotation",
    "patient_pdf": "report",
}


def stage_for_rule(rule: str, fallback: str = "") -> str:
    """Return canonical pipeline stage for a Snakemake rule name."""
    return RULE_TO_STAGE.get(rule, fallback)


def stage_pct(stage: str) -> int:
    """Return monotonic progress percentage (0..95) for a pipeline stage."""
    if stage not in STAGES_ORDER:
        return 0
    return int(((STAGES_ORDER.index(stage) + 1) / len(STAGES_ORDER)) * 95)


def emit_event(stage: str, sample: str, rule: str, state: str, message: str = "") -> None:
    """Emit a structured ORARAKSHA_EVENT JSON line on stderr."""
    canonical_stage = stage_for_rule(rule, stage)
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "stage": canonical_stage,
        "sample": sample,
        "rule": rule,
        "state": state,
        "pct": stage_pct(canonical_stage),
        "message": message,
    }
    print(f"ORARAKSHA_EVENT {json.dumps(payload)}", file=sys.stderr, flush=True)
