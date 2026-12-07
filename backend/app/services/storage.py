"""Storage helpers, path-traversal guards, output classification, and sheet validation."""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from app.config import settings

WORKFLOW_SCRIPTS = Path(settings.workflow_dir) / "scripts"
if str(WORKFLOW_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WORKFLOW_SCRIPTS))

from samplesheet import (  # noqa: E402
    check_pairs_against_fastq,
    fastq_sample_ids,
    list_fastqs,
    normalized_text,
    parse_patients,
    parse_samplesheet,
)

ALLOWED_UPLOAD_EXTENSIONS = {
    "fastq",
    "fastq.gz",
    "fq",
    "fq.gz",
    "bed",
    "vcf",
    "vcf.gz",
    "tsv",
    "csv",
    "txt",
}
BUSY_STATES = {"running", "queued", "stopping"}
KEEP_FILES = {"samplesheet.tsv", "patients.tsv", "pipeline.log", "standalone_manifest.json"}
INPUT_EXT = (".fastq", ".fastq.gz", ".fq", ".fq.gz", ".bed", ".vcf", ".vcf.gz")


def sanitize_filename(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned


def is_allowed_upload(filename: str) -> bool:
    low = filename.lower()
    return any(low.endswith("." + ext) for ext in ALLOWED_UPLOAD_EXTENSIONS)


def project_folder_path(username: str, project_id: int, project_name: str) -> Path:
    safe_user = sanitize_filename(username) or "user"
    safe_proj = sanitize_filename(project_name) or "project"
    return settings.resolved_projects_dir() / safe_user / f"project_{project_id}_{safe_proj}"


def list_project_files(project_dir: str) -> list[dict[str, object]]:
    if not project_dir or not os.path.isdir(project_dir):
        return []
    out: list[dict[str, object]] = []
    for f in sorted(os.listdir(project_dir)):
        p = os.path.join(project_dir, f)
        if os.path.isfile(p) and not f.startswith(".") and f != "pipeline.log":
            out.append({"name": f, "size_mb": round(os.path.getsize(p) / 1048576.0, 2)})
    return out


def classify_outputs(project_dir: str) -> dict[str, list[str]]:
    keys = [
        "fastqc",
        "multiqc",
        "bams",
        "qc",
        "vcf_raw",
        "vcf_filtered",
        "annovar",
        "annovar_filtered",
        "reports",
    ]
    res: dict[str, list[str]] = {k: [] for k in keys}
    if not project_dir or not os.path.isdir(project_dir):
        return res
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if fn.startswith("."):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, project_dir).replace(os.sep, "/")
            parts = rel.split("/")
            top = parts[0] if len(parts) > 1 else ""
            low = fn.lower()
            if low.endswith("_annotated.hg38_subset.csv") or low.endswith(".annovar_in.vcf"):
                continue
            if top == "mapinsights":
                if low.endswith((".html", ".zip")):
                    res["qc"].append(rel)
                continue
            if top == "reports":
                if low.endswith(".pdf"):
                    res["reports"].append(rel)
                continue
            if low.endswith("_annotated.hg38_exonic_splicing_rare.csv"):
                res["annovar_filtered"].append(rel)
            elif top == "annovar" and low.endswith(".vcf"):
                res["annovar"].append(rel)
            elif low.endswith("_fastqc.html") or low.endswith("_fastqc.zip"):
                res["fastqc"].append(rel)
            elif top == "multiqc" and low.endswith(".html"):
                res["multiqc"].append(rel)
            elif low.endswith((".bam", ".bai")):
                res["bams"].append(rel)
            elif low.endswith((".vcf", ".vcf.gz")):
                if "filtered" in low and "unfiltered" not in low:
                    res["vcf_filtered"].append(rel)
                else:
                    res["vcf_raw"].append(rel)
            elif low.endswith(("_annotated.csv", ".avinput", ".hg38_multianno.csv")):
                res["annovar"].append(rel)
    return {k: sorted(v) for k, v in res.items()}


def samplesheet_status(analysis_mode: str, project_dir: str) -> tuple[str, str]:
    """Return (state, message) where state is not_paired|missing|bad_format|pending|mismatch|ok."""
    if analysis_mode != "somatic_paired":
        return "not_paired", ""
    path = os.path.join(project_dir, "samplesheet.tsv")
    if not os.path.exists(path):
        return "missing", "Please upload a samplesheet (tumor_id, normal_id) before starting."
    with open(path, encoding="utf-8", errors="replace") as fh:
        rows, err = parse_samplesheet(fh.read())
    if err or rows is None:
        return "bad_format", f"Improper samplesheet: {err}"
    ids = fastq_sample_ids(project_dir)
    if not ids:
        return "pending", "Samplesheet saved. Upload the FASTQ files to complete the check."
    msg = check_pairs_against_fastq(rows, ids)
    if msg:
        return "mismatch", msg
    return "ok", "Samplesheet matches the uploaded FASTQ files."


def validate_and_normalize_tsv(kind: str, raw_text: str) -> tuple[str | None, str | None]:
    if kind == "samplesheet":
        rows, err = parse_samplesheet(raw_text)
        if err or rows is None:
            return None, err
        return normalized_text(("tumor_id", "normal_id"), rows), None
    if kind == "patients":
        rows, err = parse_patients(raw_text)
        if err or rows is None:
            return None, err
        return normalized_text(("sample_id", "patient_name"), rows), None
    return raw_text, None


def safe_project_file(project_dir: str, rel_path: str) -> Path | None:
    if not project_dir or not rel_path:
        return None
    base = os.path.realpath(project_dir)
    root = os.path.realpath(settings.resolved_projects_dir())
    if not base.startswith(root + os.sep):
        return None
    joined = os.path.abspath(os.path.join(base, rel_path))
    if not joined.startswith(base + os.sep):
        return None
    if os.path.basename(joined).endswith("_annotated.hg38_subset.csv"):
        return None
    # Allow top-level FASTQ symlinks created by standalone verification
    if os.path.islink(joined) and os.path.dirname(joined) == base:
        target = os.path.realpath(joined)
        return Path(target) if os.path.isfile(target) else None
    candidate = os.path.realpath(joined)
    if not candidate.startswith(base + os.sep):
        return None
    if not os.path.isfile(candidate):
        return None
    return Path(candidate)


def reset_project_outputs(project_dir: str) -> None:
    if not os.path.isdir(project_dir):
        return
    for name in os.listdir(project_dir):
        if name.startswith(".") or name in KEEP_FILES:
            continue
        path = os.path.join(project_dir, name)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        elif name.lower().endswith(INPUT_EXT):
            continue
        else:
            try:
                os.remove(path)
            except OSError:
                pass


def project_has_fastqs(project_dir: str) -> bool:
    return bool(list_fastqs(project_dir))


def project_fastq_ids(project_dir: str) -> list[str]:
    return fastq_sample_ids(project_dir)
