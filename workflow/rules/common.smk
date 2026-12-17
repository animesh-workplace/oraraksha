"""Common discovery, resource paths, and target expansion for OraRaksha."""
import glob
import os
import sys

from oraraksha_workflow_core.samplesheet import (
    check_pairs_against_fastq,
    detect_pairs,
    fastq_sample_ids,
    list_fastqs,
    match_fastq_id,
    pair_sample_id,
    read_rows,
)

PROJECT_DIR = os.path.abspath(config["project_dir"])
RESOURCES_DIR = os.path.abspath(config["resources_dir"])
ANALYSIS_MODE = config.get("analysis_mode", "somatic_paired")
PROJECT_NAME = config.get("project_name", "OraRaksha Project")
THREADS = max(1, int(config.get("threads", 8)))
# Cap per-rule threads at half of total cores when >=4 cores are available so
# independent Tumor/Normal and Somatic/Germline rules run concurrently.
RULE_THREADS = max(1, THREADS // 2) if THREADS >= 4 else THREADS
JAVA_MAX_HEAP = config.get("java_max_heap", "16g")

REF_GENOME = os.path.join(RESOURCES_DIR, "hg38", "GRCh38.p14.genome.fa")
GNOMAD_VCF = os.path.join(RESOURCES_DIR, "hg38", "af-only-gnomad.hg38.vcf.gz")
ANNOVAR_DIR = os.path.join(RESOURCES_DIR, "annovar")
ANNOVAR_TABLE = os.path.join(ANNOVAR_DIR, "table_annovar.pl")
ANNOVAR_DB = os.path.join(RESOURCES_DIR, "humandb")
MAPINSIGHTS = os.path.join(RESOURCES_DIR, "mapinsights", "mapinsights")


def _newest(pattern):
    found = sorted(glob.glob(pattern), key=lambda p: (os.path.getmtime(p), p))
    return found[-1] if found else ""


MANE_FILE = _newest(os.path.join(RESOURCES_DIR, "hg38", "MANE.GRCh38*summary*.txt*"))


def _resolve_bed():
    cfg_bed = (config.get("bed_file") or "").strip()
    if cfg_bed:
        cand = cfg_bed if os.path.isabs(cfg_bed) else os.path.join(PROJECT_DIR, cfg_bed)
        if os.path.exists(cand):
            return cand
    beds = sorted(glob.glob(os.path.join(PROJECT_DIR, "*.bed")))
    if beds:
        return beds[0]
    default_bed = os.path.join(RESOURCES_DIR, "target.bed")
    return default_bed if os.path.exists(default_bed) else ""


BED_FILE = _resolve_bed()
BED_FLAG = f"-L '{BED_FILE}'" if BED_FILE else ""

FASTQ_FILES = list_fastqs(PROJECT_DIR)
FASTQ_BASENAMES = [os.path.basename(p) for p in FASTQ_FILES]
PAIRS, SINGLES = detect_pairs(FASTQ_FILES)

PAIRED_SAMPLES = {}
for _r1, _r2 in PAIRS:
    _sid = pair_sample_id(_r1)
    PAIRED_SAMPLES[_sid] = (_r1, _r2)

SAMPLE_IDS = sorted(PAIRED_SAMPLES.keys())

SAMPLESHEET_PAIRS = {}
if ANALYSIS_MODE == "somatic_paired":
    _rows = read_rows(os.path.join(PROJECT_DIR, "samplesheet.tsv"), ("tumor_id", "normal_id"))
    _fq_ids = fastq_sample_ids(PROJECT_DIR)
    for _t, _n in _rows:
        _tsm = match_fastq_id(_t, _fq_ids) or _t
        _nsm = match_fastq_id(_n, _fq_ids) or _n
        SAMPLESHEET_PAIRS[_t] = {
            "tumor_id": _t,
            "tumor_sample": _tsm,
            "normal_id": _n,
            "normal_sample": _nsm,
        }


def call_prefixes():
    if ANALYSIS_MODE == "somatic_paired":
        return sorted(SAMPLESHEET_PAIRS.keys())
    return SAMPLE_IDS


def _fastqc_prefix(fq_basename):
    for ext in (".fastq.gz", ".fq.gz", ".fastq", ".fq"):
        if fq_basename.lower().endswith(ext):
            return fq_basename[: -len(ext)]
    return fq_basename


FASTQC_MAP = {_fastqc_prefix(b): os.path.join(PROJECT_DIR, b) for b in FASTQ_BASENAMES}


def target_outputs():
    out = [
        os.path.join(PROJECT_DIR, "multiqc", "multiqc_report.html"),
    ]
    for fq_prefix in FASTQC_MAP:
        out.append(os.path.join(PROJECT_DIR, "fastqc", f"{fq_prefix}_fastqc.zip"))
    for sid in SAMPLE_IDS:
        out.append(os.path.join(PROJECT_DIR, "bams", f"{sid}.sorted.bam.bai"))
        out.append(os.path.join(PROJECT_DIR, "mapinsights", f"{sid}_mapinsights_qc.done"))
    for prefix in call_prefixes():
        out.append(os.path.join(PROJECT_DIR, "annovar", f"{prefix}_annotated.hg38_exonic_splicing_rare.csv"))
        if ANALYSIS_MODE in ("somatic_paired", "somatic_tumoronly"):
            out.append(os.path.join(PROJECT_DIR, "annovar", f"{prefix}_germline_annotated.hg38_exonic_splicing_rare.csv"))
        out.append(os.path.join(PROJECT_DIR, "reports", f"{prefix}_report.pdf"))
    return out
