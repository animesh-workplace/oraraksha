"""Standalone host-path sample sheet verification, Visual-Linker DAG, live counters, and retention cleanup."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from oraraksha_workflow_core.progress_hook import stage_for_rule
from oraraksha_workflow_core.report_pdf import _parse_mapinsights
from oraraksha_workflow_core.samplesheet import FASTQ_EXT, detect_pairs, pair_sample_id
from sqlalchemy import select
from sqlalchemy.orm import Session

REQUIRED_COLUMNS = ("patient_id", "sample_name", "sample_type", "fastq_path")
MANIFEST_NAME = "standalone_manifest.json"


def sample_sheet_template(mode: str = "somatic_paired") -> str:
    if mode == "somatic_paired":
        return (
            "patient_id\tsample_name\tsample_type\tfastq_path\n"
            "P1\tP1_T\ttumor\t/home/user/data/P1_T_L001_R1_001.fastq.gz\n"
            "P1\tP1_T\ttumor\t/home/user/data/P1_T_L001_R2_001.fastq.gz\n"
            "P1\tP1_N\tnormal\t/home/user/data/P1_N_L001_R1_001.fastq.gz\n"
            "P1\tP1_N\tnormal\t/home/user/data/P1_N_L001_R2_001.fastq.gz\n"
        )
    stype = "tumor" if mode == "somatic_tumoronly" else "normal"
    return (
        "patient_id\tsample_name\tsample_type\tfastq_path\n"
        f"P1\tP1_S1\t{stype}\t/home/user/data/P1_S1_L001_R1_001.fastq.gz\n"
        f"P1\tP1_S1\t{stype}\t/home/user/data/P1_S1_L001_R2_001.fastq.gz\n"
    )


_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")


def _normalize_host_path(path_str: str) -> str:
    """Convert Windows paths (e.g. D:\\data\\a.fq.gz or D:/data/a.fq.gz) to WSL2 /mnt/d/... paths."""
    s = (path_str or "").strip()
    m = _WIN_DRIVE_RE.match(s)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/").lstrip("/")
        return f"/mnt/{drive}/{rest}"
    return s


def _check_fastq_file(path_str: str, raw_path: str | None = None) -> tuple[bool, str, float]:
    display_path = (raw_path or path_str or "").strip()
    if not path_str:
        return False, "No file path provided", 0.0
    p = Path(_normalize_host_path(path_str))
    if not p.is_absolute():
        return False, f"Path must be a full path (e.g. C:\\... or /home/...): {display_path}", 0.0
    if not p.name.lower().endswith(FASTQ_EXT):
        return False, "Unsupported file format (expected .fastq, .fastq.gz, .fq, or .fq.gz)", 0.0
    if not p.exists():
        return False, f"File not found: {display_path}", 0.0
    if not p.is_file():
        return False, f"Path is a folder, not a file: {display_path}", 0.0
    if not os.access(p, os.R_OK):
        return False, f"Permission denied (cannot read file): {display_path}", 0.0
    size = p.stat().st_size
    if size == 0:
        return False, f"File is empty (0 bytes): {display_path}", 0.0
    try:
        with open(p, "rb") as fh:
            head = fh.read(2)
    except OSError as exc:
        return False, f"Could not read file ({exc}): {display_path}", 0.0
    if p.name.lower().endswith(".gz"):
        if head != b"\x1f\x8b":
            return False, "File is not a valid gzip (.gz) archive", round(size / 1048576.0, 2)
    else:
        if not head.startswith(b"@"):
            return False, "File is not a valid FASTQ (must start with '@')", round(size / 1048576.0, 2)
    return True, "Verified", round(size / 1048576.0, 2)


def validate_bed_bytes(raw: bytes | None, filename: str | None) -> tuple[bool, str, int]:
    if not raw:
        return True, "Using default target BED", 0
    if filename and not filename.lower().endswith(".bed"):
        return False, "Target BED file must have a .bed extension", 0
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    regions = 0
    for idx, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith(("#", "track", "browser")):
            continue
        parts = s.split("\t") if "\t" in s else s.split()
        if len(parts) < 3:
            return False, f"BED line {idx} has fewer than 3 columns", regions
        try:
            start, end = int(parts[1]), int(parts[2])
        except ValueError:
            return False, f"BED line {idx} has non-integer start/end coordinates", regions
        if start < 0 or end <= start:
            return False, f"BED line {idx} has invalid interval ({start}..{end})", regions
        regions += 1
    if regions == 0:
        return False, "BED file contains 0 genomic intervals", 0
    return True, f"Valid BED with {regions} target intervals", regions


def build_workflow_dag(
    analysis_mode: str,
    n_fastqs: int,
    n_samples: int,
    n_patients: int,
) -> dict[str, Any]:
    calling_label = {
        "somatic_paired": "Mutect2 (Paired)",
        "somatic_tumoronly": "Mutect2 (Tumor-Only)",
        "germline": "GATK HaplotypeCaller",
    }.get(analysis_mode, "Variant Calling")
    calling_unit = "patients" if analysis_mode == "somatic_paired" else "samples"
    calling_total = n_patients if analysis_mode == "somatic_paired" else n_samples

    nodes = [
        {
            "id": "inputs",
            "stage": "inputs",
            "label": "Verified Inputs",
            "tool": "FASTQ + BED",
            "lane": "input",
            "col": 0,
            "item_unit": "fastqs",
            "total_items": n_fastqs,
            "expected_outputs": [f"{n_fastqs} symlinked FASTQs", f"{n_samples} paired samples"],
        },
        {
            "id": "fastqc",
            "stage": "fastqc",
            "label": "FastQC",
            "tool": "FastQC v0.13",
            "lane": "qc",
            "col": 1,
            "item_unit": "fastqs",
            "total_items": n_fastqs,
            "expected_outputs": ["fastqc/*_fastqc.html", "fastqc/*_fastqc.zip"],
        },
        {
            "id": "multiqc",
            "stage": "multiqc",
            "label": "MultiQC",
            "tool": "MultiQC",
            "lane": "qc",
            "col": 2,
            "item_unit": "report",
            "total_items": 1,
            "expected_outputs": ["multiqc/multiqc_report.html"],
        },
        {
            "id": "trimming",
            "stage": "trimming",
            "label": "Trimmomatic PE",
            "tool": "Trimmomatic",
            "lane": "main",
            "col": 1,
            "item_unit": "samples",
            "total_items": n_samples,
            "expected_outputs": ["trimmed/*_paired.fastq.gz"],
        },
        {
            "id": "alignment",
            "stage": "alignment",
            "label": "BWA-MEM + Samtools",
            "tool": "BWA / Samtools",
            "lane": "main",
            "col": 2,
            "item_unit": "samples",
            "total_items": n_samples,
            "expected_outputs": ["bams/*.sorted.bam", "bams/*.sorted.bam.bai"],
        },
        {
            "id": "qc",
            "stage": "qc",
            "label": "MapInsights QC",
            "tool": "MapInsights",
            "lane": "qc_branch",
            "col": 3,
            "item_unit": "samples",
            "total_items": n_samples,
            "expected_outputs": ["mapinsights/*_mapinsights_qc.zip"],
        },
        {
            "id": "calling",
            "stage": "calling",
            "label": calling_label,
            "tool": "GATK4 + BCFtools",
            "lane": "call_branch",
            "col": 3,
            "item_unit": calling_unit,
            "total_items": calling_total,
            "expected_outputs": ["variants/*.calling.vcf.gz"],
        },
        {
            "id": "annotation",
            "stage": "annotation",
            "label": "ANNOVAR + Filter",
            "tool": "ANNOVAR + Python",
            "lane": "call_branch",
            "col": 4,
            "item_unit": calling_unit,
            "total_items": calling_total,
            "expected_outputs": ["annovar/*_exonic_splicing_rare.csv"],
        },
        {
            "id": "report",
            "stage": "report",
            "label": "Patient PDF Report",
            "tool": "ReportLab + MANE",
            "lane": "final",
            "col": 5,
            "item_unit": calling_unit,
            "total_items": calling_total,
            "expected_outputs": ["reports/*_report.pdf"],
        },
    ]
    edges = [
        {"from": "inputs", "to": "fastqc"},
        {"from": "fastqc", "to": "multiqc"},
        {"from": "inputs", "to": "trimming"},
        {"from": "trimming", "to": "alignment"},
        {"from": "alignment", "to": "qc"},
        {"from": "alignment", "to": "calling"},
        {"from": "calling", "to": "annotation"},
        {"from": "annotation", "to": "report"},
        {"from": "qc", "to": "report"},
    ]
    if analysis_mode in ("somatic_paired", "somatic_tumoronly"):
        nodes.extend(
            [
                {
                    "id": "germline_calling",
                    "stage": "germline_calling",
                    "label": "HaplotypeCaller (Germline)",
                    "tool": "GATK4 + BCFtools",
                    "lane": "germline_branch",
                    "col": 3,
                    "item_unit": calling_unit,
                    "total_items": calling_total,
                    "expected_outputs": ["variants/*.germline.calling.vcf.gz"],
                },
                {
                    "id": "germline_annotation",
                    "stage": "germline_annotation",
                    "label": "Germline ANNOVAR",
                    "tool": "ANNOVAR + Python",
                    "lane": "germline_branch",
                    "col": 4,
                    "item_unit": calling_unit,
                    "total_items": calling_total,
                    "expected_outputs": ["annovar/*_germline_exonic_splicing_rare.csv"],
                },
            ]
        )
        edges.extend(
            [
                {"from": "alignment", "to": "germline_calling"},
                {"from": "germline_calling", "to": "germline_annotation"},
                {"from": "germline_annotation", "to": "report"},
            ]
        )
    return {"nodes": nodes, "edges": edges}


def verify_and_stage_inputs(
    project_dir: str,
    analysis_mode: str,
    sheet_text: str,
    bed_bytes: bytes | None = None,
    bed_filename: str | None = None,
) -> dict[str, Any]:
    raw = (sheet_text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    non_empty = [ln for ln in raw.split("\n") if ln.strip()]
    errors: list[str] = []
    row_results: list[dict[str, Any]] = []

    if not non_empty:
        return {
            "ok": False,
            "errors": ["Sample sheet is empty."],
            "rows": [],
            "pairs": [],
            "bed": {"ok": True, "message": "", "regions": 0},
            "dag": build_workflow_dag(analysis_mode, 0, 0, 0),
        }

    delim = "\t" if "\t" in non_empty[0] else ","
    reader = csv.DictReader(io.StringIO("\n".join(non_empty)), delimiter=delim)
    fieldnames = [c.strip().lower() for c in (reader.fieldnames or [])]
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
    if missing_cols:
        return {
            "ok": False,
            "errors": [f"Missing required column(s): {', '.join(missing_cols)}. Expected: {', '.join(REQUIRED_COLUMNS)}"],
            "rows": [],
            "pairs": [],
            "bed": {"ok": True, "message": "", "regions": 0},
            "dag": build_workflow_dag(analysis_mode, 0, 0, 0),
        }

    grouped_paths: dict[tuple[str, str, str], list[str]] = {}
    seen_basenames: set[str] = set()
    for row_idx, raw_row in enumerate(reader, start=2):
        norm = {k.strip().lower(): (v or "").strip().strip("\"'") for k, v in raw_row.items() if k}
        pid = norm.get("patient_id", "")
        sname = norm.get("sample_name", "")
        stype = norm.get("sample_type", "").lower()
        raw_fpath = norm.get("fastq_path", "")
        fpath = _normalize_host_path(raw_fpath)
        row_errs: list[str] = []

        if not pid:
            row_errs.append("Missing patient ID")
        if not sname:
            row_errs.append("Missing sample name")
        if stype not in ("tumor", "normal"):
            row_errs.append("Sample type must be 'tumor' or 'normal'")

        f_ok, f_msg, size_mb = _check_fastq_file(fpath, raw_path=raw_fpath)
        if not f_ok:
            row_errs.append(f_msg)
        else:
            bname = os.path.basename(fpath)
            if bname in seen_basenames:
                row_errs.append(f"Duplicate FASTQ file '{bname}' (each file can only appear once)")
            seen_basenames.add(bname)

        row_results.append(
            {
                "row": row_idx,
                "patient_id": pid,
                "sample_name": sname,
                "sample_type": stype,
                "fastq_path": raw_fpath or fpath,
                "filename": os.path.basename(fpath) if fpath else "",
                "size_mb": size_mb,
                "ok": len(row_errs) == 0,
                "message": "; ".join(row_errs) if row_errs else "Verified",
            }
        )
        if not row_errs:
            grouped_paths.setdefault((pid, sname, stype), []).append(fpath)
        else:
            errors.append(f"Row {row_idx} ({sname or 'unnamed'}): {'; '.join(row_errs)}")

    # Auto-detect R1/R2 pairs within each (patient_id, sample_name, sample_type)
    sample_records: list[dict[str, Any]] = []
    for (pid, sname, stype), paths in sorted(grouped_paths.items()):
        pairs, singles = detect_pairs(paths)
        if singles:
            errors.append(
                f"Sample '{sname}' ({stype}) is missing its R1/R2 pair for: {', '.join(os.path.basename(s) for s in singles)}"
            )
        if not pairs:
            errors.append(f"Sample '{sname}' ({stype}) has no matching R1/R2 FASTQ pair")
            continue
        for r1, r2 in pairs:
            sample_records.append(
                {
                    "patient_id": pid,
                    "sample_name": sname,
                    "sample_type": stype,
                    "r1_path": r1,
                    "r2_path": r2,
                    "fastq_id": pair_sample_id(r1),
                }
            )

    # Check tumor/normal pairing for somatic_paired
    paired_patients: list[dict[str, Any]] = []
    by_patient: dict[str, list[dict[str, Any]]] = {}
    for rec in sample_records:
        by_patient.setdefault(rec["patient_id"], []).append(rec)

    if analysis_mode == "somatic_paired":
        for pid, recs in sorted(by_patient.items()):
            tumors = [r for r in recs if r["sample_type"] == "tumor"]
            normals = [r for r in recs if r["sample_type"] == "normal"]
            if not tumors or not normals:
                errors.append(
                    f"Patient '{pid}' requires both a 'tumor' and a 'normal' sample for Somatic Paired mode."
                )
            else:
                paired_patients.append(
                    {
                        "patient_id": pid,
                        "tumor_id": tumors[0]["sample_name"],
                        "tumor_fastq_id": tumors[0]["fastq_id"],
                        "normal_id": normals[0]["sample_name"],
                        "normal_fastq_id": normals[0]["fastq_id"],
                    }
                )
    else:
        for rec in sample_records:
            paired_patients.append(
                {
                    "patient_id": rec["patient_id"],
                    "tumor_id": rec["sample_name"],
                    "tumor_fastq_id": rec["fastq_id"],
                    "normal_id": "",
                    "normal_fastq_id": "",
                }
            )

    bed_ok, bed_msg, bed_regions = validate_bed_bytes(bed_bytes, bed_filename)
    if not bed_ok:
        errors.append(f"Target BED: {bed_msg}")

    n_fastqs = sum(2 for _ in sample_records)
    n_samples = len(sample_records)
    n_patients = len(paired_patients)
    dag = build_workflow_dag(analysis_mode, n_fastqs, n_samples, n_patients)
    ok = len(errors) == 0 and n_samples > 0

    if ok:
        pdir = Path(project_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        # Clean previous FASTQ symlinks before re-staging
        for existing in pdir.iterdir():
            if existing.is_symlink() and existing.name.lower().endswith(FASTQ_EXT):
                existing.unlink(missing_ok=True)
        for rec in sample_records:
            for src in (rec["r1_path"], rec["r2_path"]):
                dst = pdir / os.path.basename(src)
                if dst.exists() or dst.is_symlink():
                    dst.unlink(missing_ok=True)
                os.symlink(src, dst)
        if bed_bytes:
            (pdir / "target.bed").write_bytes(bed_bytes)
        if analysis_mode == "somatic_paired":
            ss_lines = ["tumor_id\tnormal_id"]
            for pair in paired_patients:
                ss_lines.append(f"{pair['tumor_id']}\t{pair['normal_id']}")
            (pdir / "samplesheet.tsv").write_text("\n".join(ss_lines) + "\n", encoding="utf-8")
        pt_lines = ["sample_id\tpatient_name"]
        for rec in sample_records:
            pt_lines.append(f"{rec['sample_name']}\t{rec['patient_id']}")
        (pdir / "patients.tsv").write_text("\n".join(pt_lines) + "\n", encoding="utf-8")

        manifest = {
            "analysis_mode": analysis_mode,
            "rows": row_results,
            "samples": sample_records,
            "pairs": paired_patients,
            "bed": {"filename": "target.bed" if bed_bytes else None, "regions": bed_regions},
            "counts": {"fastqs": n_fastqs, "samples": n_samples, "patients": n_patients},
            "dag": dag,
        }
        (pdir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return {
        "ok": ok,
        "errors": errors,
        "rows": row_results,
        "samples": sample_records,
        "pairs": paired_patients,
        "bed": {"ok": bed_ok, "message": bed_msg, "regions": bed_regions},
        "counts": {"fastqs": n_fastqs, "samples": n_samples, "patients": n_patients},
        "dag": dag,
    }


def load_manifest(project_dir: str) -> dict[str, Any] | None:
    mp = Path(project_dir) / MANIFEST_NAME
    if not mp.is_file():
        return None
    try:
        return json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _stage_outputs_on_disk(project_dir: str) -> dict[str, list[str]]:
    pdir = Path(project_dir)
    out: dict[str, list[str]] = {
        "inputs": [],
        "fastqc": [],
        "multiqc": [],
        "trimming": [],
        "alignment": [],
        "qc": [],
        "calling": [],
        "germline_calling": [],
        "annotation": [],
        "germline_annotation": [],
        "report": [],
    }
    if not pdir.is_dir():
        return out
    for f in sorted(pdir.iterdir()):
        if f.name.lower().endswith(FASTQ_EXT) or f.name.lower().endswith(".bed"):
            out["inputs"].append(f.name)
    mapping = [
        ("fastqc", "fastqc", (".html", ".zip")),
        ("multiqc", "multiqc", (".html",)),
        ("trimming", "trimmed", (".fastq.gz", ".fq.gz")),
        ("alignment", "bams", (".bam", ".bai")),
        ("qc", "mapinsights", (".zip", ".html")),
        ("calling", "variants", (".vcf.gz", ".tbi")),
        ("annotation", "annovar", (".csv", ".vcf")),
        ("report", "reports", (".pdf",)),
    ]
    for stage_key, sub, exts in mapping:
        sp = pdir / sub
        if not sp.is_dir():
            continue
        for root, dirs, files in os.walk(sp):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fn in sorted(files):
                if fn.endswith("_annotated.hg38_subset.csv") or fn.endswith(".annovar_in.vcf"):
                    continue
                if fn.lower().endswith(exts):
                    rel = os.path.relpath(os.path.join(root, fn), project_dir).replace(os.sep, "/")
                    target_key = stage_key
                    if stage_key == "calling" and ".germline." in fn:
                        target_key = "germline_calling"
                    elif stage_key == "annotation" and "_germline_" in fn:
                        target_key = "germline_annotation"
                    out[target_key].append(rel)
    return out


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def load_run_chain_events(db: Session, project_id: int, latest_run: Any) -> list[Any]:
    """Load events for the current run, or from the latest fresh run through latest_run when resuming."""
    from app.db.models import JobEvent, JobRun

    if latest_run is None:
        return []
    if getattr(latest_run, "snakemake_mode", "fresh") != "resume":
        return list(
            db.execute(select(JobEvent).where(JobEvent.job_run_id == latest_run.id).order_by(JobEvent.id.asc()))
            .scalars()
            .all()
        )
    runs = list(
        db.execute(
            select(JobRun)
            .where(JobRun.project_id == project_id, JobRun.id <= latest_run.id)
            .order_by(JobRun.id.desc())
        )
        .scalars()
        .all()
    )
    chain_ids: list[int] = []
    for r in runs:
        chain_ids.append(r.id)
        if r.snakemake_mode != "resume":
            break
    return list(
        db.execute(
            select(JobEvent)
            .where(JobEvent.job_run_id.in_(chain_ids))
            .order_by(JobEvent.job_run_id.asc(), JobEvent.id.asc())
        )
        .scalars()
        .all()
    )


def compute_workflow_state(
    project_dir: str,
    analysis_mode: str,
    project_status: str,
    retention_policy: str,
    events: list[Any],
    active_run_id: int | None = None,
    run_started_at: datetime | None = None,
    run_finished_at: datetime | None = None,
) -> dict[str, Any]:
    manifest = load_manifest(project_dir)
    if manifest and "dag" in manifest:
        dag = manifest["dag"]
        counts = manifest.get("counts", {"fastqs": 0, "samples": 0, "patients": 0})
        node_ids = {n["id"] for n in dag.get("nodes", [])}
        if analysis_mode in ("somatic_paired", "somatic_tumoronly") and "germline_calling" not in node_ids:
            dag = build_workflow_dag(
                analysis_mode,
                int(counts.get("fastqs", 0)),
                int(counts.get("samples", 0)),
                int(counts.get("patients", 0)),
            )
    else:
        fqs = [f for f in os.listdir(project_dir) if f.lower().endswith(FASTQ_EXT)] if os.path.isdir(project_dir) else []
        n_fq = len(fqs)
        n_sm = max(n_fq // 2, 0)
        n_pt = max(n_sm // 2, 1) if analysis_mode == "somatic_paired" and n_sm else n_sm
        counts = {"fastqs": n_fq, "samples": n_sm, "patients": n_pt}
        dag = build_workflow_dag(analysis_mode, n_fq, n_sm, n_pt)

    # Map Snakemake rule/stage events into our DAG node IDs
    item_states: dict[str, dict[str, str]] = {n["id"]: {} for n in dag["nodes"]}
    stage_started: dict[str, str] = {}
    stage_finished: dict[str, str] = {}

    for ev in events:
        rule = (getattr(ev, "rule_name", "") or "").strip()
        stage = (getattr(ev, "stage", "") or "").strip()
        sample = (getattr(ev, "sample_id", "") or "project").strip()
        state = (getattr(ev, "state", "") or "").strip()
        ts = getattr(ev, "created_at", None)
        ts_iso = _iso_utc(ts) or ""

        resolved_stage = stage_for_rule(rule, stage) if rule else stage
        if rule == "patient_pdf":
            node_id = "report"
        elif resolved_stage in item_states:
            node_id = resolved_stage
        else:
            continue

        if rule == "snakemake":
            continue

        ev_run_id = getattr(ev, "job_run_id", None)
        if active_run_id is not None and ev_run_id is not None and ev_run_id != active_run_id:
            # On resume, carry forward only completed items from earlier runs in the chain.
            if state not in ("completed", "finished"):
                continue

        item_states[node_id][sample] = state
        if state == "running" and node_id not in stage_started:
            stage_started[node_id] = ts_iso
        if state in ("completed", "finished", "error"):
            stage_finished[node_id] = ts_iso

    disk_outputs = _stage_outputs_on_disk(project_dir)
    enriched_nodes = []
    for node in dag["nodes"]:
        nid = node["id"]
        total = int(node["total_items"])
        if nid == "inputs":
            if total > 0:
                status = "completed"
            elif project_status in ("error", "failed", "stopped"):
                status = "failed"
            else:
                status = "queued"
            processing = 0
            processed = total
            failed = 0
            items = [{"id": f, "state": "completed"} for f in disk_outputs["inputs"]]
        else:
            imap = item_states.get(nid, {})
            processing = sum(1 for s in imap.values() if s == "running")
            processed = sum(1 for s in imap.values() if s in ("completed", "finished"))
            failed = sum(1 for s in imap.values() if s in ("error", "failed"))
            if project_status == "finished" and total > 0 and processed == 0 and disk_outputs.get(nid):
                processed = total
            is_completed = (total > 0 and processed >= total) or (
                project_status == "finished" and nid == "report" and bool(disk_outputs["report"])
            )
            if is_completed:
                status = "completed"
            elif project_status in ("error", "failed", "stopped"):
                status = "failed"
                processing = 0
            elif failed > 0:
                status = "failed"
            elif processing > 0:
                status = "running"
            else:
                status = "queued"
            items = [{"id": k, "state": v} for k, v in sorted(imap.items())]

        enriched_nodes.append(
            {
                **node,
                "status": status,
                "processing_count": processing,
                "processed_count": min(processed, total) if total > 0 else processed,
                "failed_count": failed,
                "started_at": stage_started.get(nid),
                "finished_at": stage_finished.get(nid),
                "items": items,
                "outputs": disk_outputs.get(nid, []),
            }
        )

    return {
        "analysis_mode": analysis_mode,
        "status": project_status,
        "retention_policy": retention_policy,
        "started_at": _iso_utc(run_started_at),
        "finished_at": _iso_utc(run_finished_at),
        "counts": counts,
        "nodes": enriched_nodes,
        "edges": dag["edges"],
    }


def apply_retention_policy(project_dir: str, policy: str) -> dict[str, int]:
    """Delete intermediate files according to keep_all | keep_final_and_bams | final_only."""
    removed_files = 0
    if policy == "keep_all" or not os.path.isdir(project_dir):
        return {"removed_files": 0}

    pdir = Path(project_dir)

    def _rm(p: Path) -> None:
        nonlocal removed_files
        if p.is_dir() and not p.is_symlink():
            for _r, _d, fs in os.walk(p):
                removed_files += len(fs)
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists() or p.is_symlink():
            p.unlink(missing_ok=True)
            removed_files += 1

    # Always drop trimmed FASTQs and unfiltered/intermediate VCFs when not keep_all
    _rm(pdir / "trimmed")
    variants_dir = pdir / "variants"
    if variants_dir.is_dir():
        for fn in variants_dir.iterdir():
            low = fn.name.lower()
            if "unfiltered" in low or ".raw." in low or ".flagged." in low or ".pass." in low:
                _rm(fn)

    if policy == "final_only":
        _rm(pdir / "bams")
        ann_dir = pdir / "annovar"
        if ann_dir.is_dir():
            for fn in ann_dir.iterdir():
                if not fn.name.endswith("_exonic_splicing_rare.csv"):
                    _rm(fn)
        if variants_dir.is_dir():
            _rm(variants_dir)

    return {"removed_files": removed_files}


def _parse_iso_ts(val: str | None) -> float | None:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _dir_size_mb(path: Path) -> float:
    if not path.is_dir():
        return 0.0
    total = 0
    for root, _dirs, files in os.walk(path):
        for fn in files:
            fp = Path(root) / fn
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                pass
    return round(total / 1048576.0, 2)


def _parse_fastqc_zips(pdir: Path) -> dict[str, Any]:
    fq_dir = pdir / "fastqc"
    samples: list[dict[str, Any]] = []
    pass_c = warn_c = fail_c = 0
    if fq_dir.is_dir():
        for zp in sorted(fq_dir.glob("*_fastqc.zip")):
            reads = 0
            gc = 0.0
            label = zp.name.replace("_fastqc.zip", "")
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    for member in zf.namelist():
                        if member.endswith("fastqc_data.txt"):
                            with zf.open(member) as fh:
                                for raw in fh:
                                    line = raw.decode("utf-8", errors="replace").strip()
                                    if line.startswith("Total Sequences\t"):
                                        reads = int(line.split("\t", 1)[1].strip())
                                    elif line.startswith("%GC\t"):
                                        gc = float(line.split("\t", 1)[1].strip())
                                    elif line.startswith(">>END_MODULE"):
                                        break
                        elif member.endswith("summary.txt"):
                            with zf.open(member) as fh:
                                for raw in fh:
                                    status = raw.decode("utf-8", errors="replace").split("\t", 1)[0].strip().upper()
                                    if status == "PASS":
                                        pass_c += 1
                                    elif status == "WARN":
                                        warn_c += 1
                                    elif status == "FAIL":
                                        fail_c += 1
            except (OSError, ValueError, zipfile.BadZipFile):
                continue
            samples.append({"name": label, "reads_m": round(reads / 1_000_000.0, 3), "reads": reads, "gc_pct": gc})
    total_reads = sum(s["reads"] for s in samples)
    avg_gc = round(sum(s["gc_pct"] for s in samples) / len(samples), 1) if samples else 0.0
    return {
        "total_reads": total_reads,
        "total_reads_m": round(total_reads / 1_000_000.0, 2),
        "avg_gc_pct": avg_gc,
        "pass_modules": pass_c,
        "warn_modules": warn_c,
        "fail_modules": fail_c,
        "samples": samples,
    }


_CLINSIG_CATEGORIES = [
    "Pathogenic",
    "Likely Pathogenic",
    "VUS / Conflicting",
    "Benign / Likely Benign",
    "Unannotated",
]

_CONS_PRIORITY = {
    "frameshift": 4,
    "stopgain": 4,
    "stoploss": 4,
    "splicing": 3,
    "nonsynonymous SNV": 2,
    "nonframeshift": 1,
}


def _classify_clinsig(raw: str) -> str:
    val = (raw or "").strip().lower()
    if not val or val in (".", "na", "not_provided"):
        return "Unannotated"
    if "conflicting" in val or "uncertain" in val or "vus" in val:
        return "VUS / Conflicting"
    if "likely_pathogenic" in val or "likely pathogenic" in val:
        return "Likely Pathogenic"
    if "pathogenic" in val:
        return "Pathogenic"
    if "benign" in val:
        return "Benign / Likely Benign"
    return "Unannotated"


def _cons_rank(cons: str) -> int:
    low = cons.lower()
    for key, rank in _CONS_PRIORITY.items():
        if key.lower() in low:
            return rank
    return 0


def _to_float(raw: str | None) -> float | None:
    s = (raw or "").strip()
    if not s or s in (".", "NA"):
        return None
    try:
        return float(s.rstrip("%"))
    except ValueError:
        return None


def _parse_coverage_qc(pdir: Path) -> dict[str, Any]:
    mi_dir = pdir / "mapinsights"
    samples: list[dict[str, Any]] = []
    if mi_dir.is_dir():
        for sub in sorted(mi_dir.iterdir()):
            if not sub.is_dir():
                continue
            cov, mq = _parse_mapinsights(str(sub))
            if cov is not None or mq is not None:
                samples.append(
                    {
                        "sample": sub.name,
                        "mean_coverage": round(cov, 1) if cov is not None else None,
                        "mean_mq": round(mq, 1) if mq is not None else None,
                    }
                )
    covs = [s["mean_coverage"] for s in samples if s["mean_coverage"] is not None]
    mqs = [s["mean_mq"] for s in samples if s["mean_mq"] is not None]
    return {
        "mean_coverage": round(sum(covs) / len(covs), 1) if covs else None,
        "mean_mq": round(sum(mqs) / len(mqs), 1) if mqs else None,
        "samples": samples,
    }


def _parse_annovar_stats(pdir: Path) -> dict[str, Any]:
    ann_dir = pdir / "annovar"
    consequences: Counter[str] = Counter()
    genes: Counter[str] = Counter()
    per_sample: list[dict[str, Any]] = []
    vaf_depth: list[dict[str, Any]] = []
    clinsig_som: Counter[str] = Counter()
    clinsig_germ: Counter[str] = Counter()
    matrix: dict[str, dict[str, dict[str, Any]]] = {}
    sample_order: list[str] = []
    total_variants = 0
    snv_count = 0
    indel_count = 0

    if ann_dir.is_dir():
        csv_files = sorted(ann_dir.glob("*_exonic_splicing_rare.csv"))
        if not csv_files:
            csv_files = [p for p in sorted(ann_dir.glob("*.csv")) if not p.name.endswith("_annotated.hg38_subset.csv")]
        for cf in csv_files:
            is_germline = "_germline_" in cf.name
            origin = "Germline" if is_germline else "Somatic"
            sample_label = (
                cf.name.replace("_germline_annotated.hg38_exonic_splicing_rare.csv", "")
                .replace("_annotated.hg38_exonic_splicing_rare.csv", "")
                .replace("_exonic_splicing_rare.csv", "")
                .replace(".csv", "")
            )
            if sample_label not in sample_order:
                sample_order.append(sample_label)
            scount = 0
            try:
                with open(cf, "r", encoding="utf-8", errors="replace", newline="") as fh:
                    reader = csv.DictReader(fh)
                    for row in reader:
                        scount += 1
                        total_variants += 1
                        ref = (row.get("Ref") or row.get("REF") or "").strip()
                        alt = (row.get("Alt") or row.get("ALT") or "").strip()
                        if len(ref) == 1 and len(alt) == 1 and ref != "-" and alt != "-":
                            snv_count += 1
                        else:
                            indel_count += 1
                        gene = (row.get("Gene.refGene") or row.get("Gene") or "").split(";")[0].split(",")[0].strip()
                        if gene and gene != ".":
                            genes[gene] += 1
                        cons = (
                            row.get("ExonicFunc.refGene")
                            or row.get("Func.refGene")
                            or row.get("Consequence")
                            or "other"
                        ).strip()
                        if not cons or cons == ".":
                            cons = (row.get("Func.refGene") or "splicing").strip() or "other"
                        consequences[cons] += 1

                        clinsig_cat = _classify_clinsig(row.get("CLNSIG") or "")
                        if is_germline:
                            clinsig_germ[clinsig_cat] += 1
                        else:
                            clinsig_som[clinsig_cat] += 1

                        vaf_val = _to_float(row.get("Tumor_VAF") or row.get("VAF"))
                        dp_val = _to_float(row.get("Tumor_DP") or row.get("DP"))
                        if vaf_val is not None and dp_val is not None and dp_val > 0:
                            vaf_pct = round(vaf_val * 100.0 if vaf_val <= 1.0 else vaf_val, 1)
                            if len(vaf_depth) < 400:
                                vaf_depth.append(
                                    {
                                        "gene": gene or ".",
                                        "sample": sample_label,
                                        "origin": origin,
                                        "vaf": min(max(vaf_pct, 0.0), 100.0),
                                        "dp": int(round(dp_val)),
                                        "consequence": cons,
                                    }
                                )

                        if gene and gene != ".":
                            s_map = matrix.setdefault(sample_label, {})
                            prev = s_map.get(gene)
                            if prev is None or _cons_rank(cons) > _cons_rank(prev["consequence"]):
                                s_map[gene] = {
                                    "consequence": cons,
                                    "origin": origin,
                                }
            except OSError:
                continue
            per_sample.append({"sample": f"{sample_label} ({origin})" if is_germline else sample_label, "count": scount})

    onco_genes = [g for g, _ in genes.most_common(10)]
    onco_samples = sample_order[:12]
    onco_cells: list[dict[str, Any]] = []
    for s_idx, s_name in enumerate(onco_samples):
        s_map = matrix.get(s_name, {})
        for g_idx, g_name in enumerate(onco_genes):
            hit = s_map.get(g_name)
            if hit:
                onco_cells.append(
                    {
                        "sample_idx": s_idx,
                        "gene_idx": g_idx,
                        "sample": s_name,
                        "gene": g_name,
                        "consequence": hit["consequence"],
                        "origin": hit["origin"],
                    }
                )

    return {
        "total_variants": total_variants,
        "snv_count": snv_count,
        "indel_count": indel_count,
        "unique_genes": len(genes),
        "consequences": [{"name": k, "value": v} for k, v in consequences.most_common(6)],
        "top_genes": [{"gene": k, "count": v} for k, v in genes.most_common(8)],
        "per_sample": per_sample,
        "vaf_depth": vaf_depth,
        "clinsig": {
            "categories": _CLINSIG_CATEGORIES,
            "somatic": [clinsig_som[c] for c in _CLINSIG_CATEGORIES],
            "germline": [clinsig_germ[c] for c in _CLINSIG_CATEGORIES],
            "pathogenic_total": (
                clinsig_som["Pathogenic"]
                + clinsig_som["Likely Pathogenic"]
                + clinsig_germ["Pathogenic"]
                + clinsig_germ["Likely Pathogenic"]
            ),
        },
        "oncoprint": {
            "genes": onco_genes,
            "samples": onco_samples,
            "cells": onco_cells,
        },
    }


def compute_project_stats(project_dir: str, wf_state: dict[str, Any]) -> dict[str, Any]:
    pdir = Path(project_dir)
    nodes = wf_state.get("nodes", [])
    work_nodes = [n for n in nodes if n.get("id") != "inputs"]
    completed = sum(1 for n in work_nodes if n.get("status") == "completed")
    running = sum(1 for n in work_nodes if n.get("status") == "running")
    failed = sum(1 for n in work_nodes if n.get("status") == "failed")
    total_stages = len(work_nodes)
    completion_pct = round((completed / total_stages) * 100) if total_stages else 0

    stage_series = []
    total_unlocked = 0
    for n in work_nodes:
        t0 = _parse_iso_ts(n.get("started_at"))
        t1 = _parse_iso_ts(n.get("finished_at"))
        dur = round(max(t1 - t0, 0.0), 1) if (t0 is not None and t1 is not None and t1 >= t0) else None
        out_len = len(n.get("outputs") or [])
        total_unlocked += out_len
        stage_series.append(
            {
                "id": n.get("id"),
                "label": n.get("label"),
                "status": n.get("status", "queued"),
                "processed": n.get("processed_count", 0),
                "total": n.get("total_items", 0),
                "outputs": out_len,
                "duration_sec": dur,
            }
        )

    storage_dirs = [
        ("BAMs", "bams"),
        ("Trimmed", "trimmed"),
        ("Variants", "variants"),
        ("ANNOVAR", "annovar"),
        ("FastQC", "fastqc"),
        ("MapInsights", "mapinsights"),
        ("Reports", "reports"),
    ]
    storage_breakdown: list[dict[str, Any]] = []
    for label, sub in storage_dirs:
        mb = _dir_size_mb(pdir / sub)
        if mb > 0:
            storage_breakdown.append({"name": label, "mb": mb})
    total_mb = round(sum(float(item["mb"]) for item in storage_breakdown), 2)

    return {
        "pipeline": {
            "completed_stages": completed,
            "running_stages": running,
            "failed_stages": failed,
            "total_stages": total_stages,
            "completion_pct": completion_pct,
            "unlocked_files": total_unlocked,
            "stages": stage_series,
        },
        "fastqc": _parse_fastqc_zips(pdir),
        "coverage": _parse_coverage_qc(pdir),
        "variants": _parse_annovar_stats(pdir),
        "storage": {
            "total_mb": total_mb,
            "breakdown": storage_breakdown,
        },
    }
