"""OraRaksha: Celery task + pipeline + sheet helpers + patient PDF report."""
import csv
import glob
import gzip
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import base64
import time
from datetime import datetime

from celery import Celery
from sqlalchemy import create_engine, text

import config

# --------------------------------------------------------------------------------------
# Celery + database
# --------------------------------------------------------------------------------------
celery = Celery("tasks", broker=config.CELERY_BROKER_URL, backend=config.CELERY_RESULT_BACKEND)
celery.conf.task_track_started = True

DATABASE_URL = os.environ.get("DATABASE_URL") or "sqlite:///" + os.path.join(config.DATA_DIR, "db", "app.db")
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)

SUBSET_SUFFIX = "_annotated.hg38_subset.csv"
FINAL_SUFFIX = "_annotated.hg38_exonic_splicing_rare.csv"
BUSY_STATES = ("running", "queued", "stopping")


def db_get_project(pid):
    with engine.connect() as c:
        row = c.execute(text("select id, name, analysis_mode, bed_file, status, stage, directory "
                             "from project where id=:i"), {"i": pid}).fetchone()
    if not row:
        return None
    return dict(zip(("id", "name", "analysis_mode", "bed_file", "status", "stage", "directory"), row))


def db_update_project(pid, **fields):
    if not fields:
        return
    sets = ", ".join("%s=:%s" % (k, k) for k in fields)
    params = dict(fields)
    params["i"] = pid
    with engine.begin() as c:
        c.execute(text("update project set %s where id=:i" % sets), params)


def recover_orphaned_projects():
    try:
        with engine.begin() as c:
            c.execute(text("update project set status='error', error_message='Interrupted by a restart' "
                           "where status in ('running','queued','stopping')"))
    except Exception:
        pass


if os.environ.get("CELERY_WORKER_INIT") == "1" or (
    len(sys.argv) > 0 and "celery" in os.path.basename(sys.argv[0])
):
    recover_orphaned_projects()

# --------------------------------------------------------------------------------------
# Stop system
# --------------------------------------------------------------------------------------


class PipelineStopped(BaseException):
    pass


def _flag(project_dir, name):
    return os.path.join(project_dir, name)


def stop_requested(project_dir):
    return os.path.exists(_flag(project_dir, ".stop_requested"))


def clear_stop(project_dir):
    for n in (".stop_requested", ".running_pgids", ".task_id"):
        try:
            os.remove(_flag(project_dir, n))
        except OSError:
            pass


def write_task_id(project_dir, task_id):
    with open(_flag(project_dir, ".task_id"), "w") as f:
        f.write(str(task_id))


def kill_running_commands(project_dir):
    p = _flag(project_dir, ".running_pgids")
    if not os.path.exists(p):
        return
    try:
        with open(p) as f:
            pgids = [int(x) for x in f.read().split() if x.strip().isdigit()]
    except Exception:
        pgids = []
    for pg in pgids:
        try:
            os.killpg(pg, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        os.remove(p)
    except OSError:
        pass


def request_stop(project_dir):
    with open(_flag(project_dir, ".stop_requested"), "w") as f:
        f.write(datetime.utcnow().isoformat())
    tid_file = _flag(project_dir, ".task_id")
    if os.path.exists(tid_file):
        try:
            tid = open(tid_file).read().strip()
            if tid:
                celery.control.revoke(tid, terminate=False)
        except Exception:
            pass
    kill_running_commands(project_dir)


KEEP_FILES = {"samplesheet.tsv", "patients.tsv", "pipeline.log"}
INPUT_EXT = (".fastq", ".fastq.gz", ".fq", ".fq.gz", ".bed", ".vcf", ".vcf.gz")


def reset_project_outputs(project_dir):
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


def _register_pgid(project_dir, pgid):
    with open(_flag(project_dir, ".running_pgids"), "a") as f:
        f.write("%d\n" % pgid)


def _unregister_pgid(project_dir, pgid):
    p = _flag(project_dir, ".running_pgids")
    try:
        with open(p) as f:
            rest = [x for x in f.read().split() if x != str(pgid)]
        with open(p, "w") as f:
            f.write("\n".join(rest) + ("\n" if rest else ""))
    except OSError:
        pass


def log(logfile, msg):
    with open(logfile, "a") as f:
        f.write("[%s] %s\n" % (datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), msg))


def run_cmd_log(cmd, cwd, logfile, env=None, timeout=None):
    """Run a shell command in its own process group; log everything; return rc."""
    if stop_requested(cwd):
        raise PipelineStopped()
    timeout = timeout or config.STAGE_TIMEOUT_SECONDS
    log(logfile, "=== RUNNING: %s" % cmd)
    proc = subprocess.Popen(cmd, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, preexec_fn=os.setsid, executable="/bin/bash")
    pgid = proc.pid
    _register_pgid(cwd, pgid)
    rc = -1
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass
            out, err = proc.communicate()
            log(logfile, "TIMEOUT after %s seconds" % timeout)
            rc = -1
        log(logfile, "STDOUT:\n%s" % out.decode("utf-8", "replace")[-20000:])
        log(logfile, "STDERR:\n%s" % err.decode("utf-8", "replace")[-20000:])
        log(logfile, "return code: %s" % rc)
    finally:
        _unregister_pgid(cwd, pgid)
    if stop_requested(cwd):
        raise PipelineStopped()
    return rc


# --------------------------------------------------------------------------------------
# FASTQ discovery and sheet helpers (also used by app.py)
# --------------------------------------------------------------------------------------
FASTQ_EXT = (".fastq", ".fastq.gz", ".fq", ".fq.gz")


def list_fastqs(project_dir):
    if not os.path.isdir(project_dir):
        return []
    return sorted(os.path.join(project_dir, f) for f in os.listdir(project_dir)
                  if f.lower().endswith(FASTQ_EXT) and not f.startswith("."))


_PAIR_TOKENS = [("_R1", "_R2"), ("_1.", "_2."), (".1.", ".2."), (".1", ".2")]


def _swap_last(name, a, b):
    i = name.rfind(a)
    if i < 0:
        return None
    return name[:i] + b + name[i + len(a):]


def detect_pairs(files):
    """Return (pairs, singles); pairs = [(r1_path, r2_path)]."""
    by_name = {os.path.basename(f): f for f in files}
    used = set()
    pairs = []
    for name in sorted(by_name):
        if name in used:
            continue
        for a, b in _PAIR_TOKENS:
            if a in name:
                partner = _swap_last(name, a, b)
                if partner and partner in by_name and partner != name and partner not in used:
                    pairs.append((by_name[name], by_name[partner]))
                    used.update([name, partner])
                    break
    # prefix grouping for what is left
    groups = {}
    for name in sorted(by_name):
        if name in used:
            continue
        m = re.match(r"^(.*?)[._]?(?:R)?([12])(?:[._].*)?$", name)
        if m:
            groups.setdefault(m.group(1), []).append((m.group(2), name))
    for _, items in groups.items():
        nums = sorted(n for n, _ in items)
        if len(items) == 2 and nums == ["1", "2"]:
            r1 = [nm for n, nm in items if n == "1"][0]
            r2 = [nm for n, nm in items if n == "2"][0]
            pairs.append((by_name[r1], by_name[r2]))
            used.update([r1, r2])
    singles = [by_name[n] for n in sorted(by_name) if n not in used]
    return pairs, singles


def pair_sample_id(r1):
    return os.path.basename(r1).split("_R1")[0].split(".")[0]


def fastq_sample_ids(project_dir):
    pairs, singles = detect_pairs(list_fastqs(project_dir))
    ids = [pair_sample_id(r1) for r1, _ in pairs]
    ids += [os.path.basename(s).split(".")[0] for s in singles]
    return sorted(set(ids))


def _clean_cell(s):
    return s.strip().strip("\"'").strip()


def parse_two_columns(text_in, expected):
    """Strict two-column parser. Returns (rows, error_message)."""
    raw = (text_in or "").lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in raw.split("\n") if ln.strip()]
    if not lines:
        return None, "the file is empty"
    delim = "\t" if "\t" in lines[0] else ","
    header = [_clean_cell(c).lower() for c in lines[0].split(delim)]
    if header != list(expected):
        return None, "the first line must be the header '%s' (found '%s')" % (
            delim.replace("\t", "TAB") .join(expected), " | ".join(header))
    rows = []
    for n, ln in enumerate(lines[1:], start=2):
        cells = [_clean_cell(c) for c in ln.split(delim)]
        if len(cells) != 2 or not all(cells):
            return None, "line %d must contain exactly two non-empty values" % n
        rows.append((cells[0], cells[1]))
    if not rows:
        return None, "the file has no data rows"
    return rows, None


def parse_samplesheet(text_in):
    rows, err = parse_two_columns(text_in, ("tumor_id", "normal_id"))
    if err:
        return None, err
    seen = set()
    for t, n in rows:
        if t == n:
            return None, "tumor_id and normal_id are the same ('%s')" % t
        if t in seen:
            return None, "duplicate tumor_id '%s'" % t
        seen.add(t)
    return rows, None


def parse_patients(text_in):
    rows, err = parse_two_columns(text_in, ("sample_id", "patient_name"))
    if err:
        return None, err
    seen = set()
    for s, _ in rows:
        if s in seen:
            return None, "duplicate sample_id '%s'" % s
        seen.add(s)
    return rows, None


def normalized_text(header, rows):
    return "\t".join(header) + "\n" + "".join("%s\t%s\n" % (a, b) for a, b in rows)


def match_fastq_id(sheet_id, fastq_ids):
    if sheet_id in fastq_ids:
        return sheet_id
    cands = [f for f in fastq_ids if f.startswith(sheet_id + "_")]
    if len(cands) == 1:
        return cands[0]
    return None


def check_pairs_against_fastq(rows, fastq_ids):
    """Return None if every id matches, else a message."""
    problems = []
    for t, n in rows:
        for label, v in (("tumor_id", t), ("normal_id", n)):
            if match_fastq_id(v, fastq_ids) is None:
                problems.append("%s '%s'" % (label, v))
    if not problems:
        return None
    return ("These samplesheet ids do not match the uploaded FASTQ files: %s. FASTQ sample ids found: %s"
            % (", ".join(problems), ", ".join(fastq_ids) if fastq_ids else "none"))


def read_rows(path, header):
    if not os.path.exists(path):
        return []
    rows, err = parse_two_columns(open(path, encoding="utf-8", errors="replace").read(), header)
    return rows or []


# --------------------------------------------------------------------------------------
# Constants for analysis
# --------------------------------------------------------------------------------------
TUMORONLY = ("FORMAT/DP[0] >= 10 && FORMAT/AD[0:1] >= 3 && (FORMAT/AD[0:1] / (FORMAT/AD[0:0] + FORMAT/AD[0:1])) >= 0.10 "
             "&& FORMAT/SB[0:2] >= 1 && FORMAT/SB[0:3] >= 1")
PAIRED = ("FORMAT/DP[1] >= 10 && FORMAT/DP[0] >= 8 && FORMAT/AD[1:1] >= 3 && FORMAT/AD[0:1] == 0 && "
          "(FORMAT/AD[1:1] / (FORMAT/AD[1:0] + FORMAT/AD[1:1])) >= 0.10 && FORMAT/SB[1:2] >= 1 && FORMAT/SB[1:3] >= 1")
GERMLINE = ("FORMAT/DP[0] >= 8 && FORMAT/AD[0:1] >= 3 && "
            "(FORMAT/AD[0:1] / (FORMAT/AD[0:0] + FORMAT/AD[0:1])) >= 0.20")

ANNOVAR_PROTOCOL = ("refGene,avsnp150,clinvar_20210501,1000g2015aug_all,1000g2015aug_afr,1000g2015aug_amr,"
                    "1000g2015aug_eas,1000g2015aug_eur,1000g2015aug_sas,gnomad211_exome")
ANNOVAR_OPERATION = "g,f,f,f,f,f,f,f,f,f"

ANNOT_TAGS = ["Func.refGene", "ExonicFunc.refGene", "AAChange.refGene", "Gene.refGene", "GeneDetail.refGene",
              "CLNSIG", "1000g2015aug_all", "1000g2015aug_afr", "1000g2015aug_amr", "1000g2015aug_eas",
              "1000g2015aug_eur", "1000g2015aug_sas", "AF", "AF_popmax", "non_cancer_AF_popmax"]
G1000_TAGS = ["1000g2015aug_all", "1000g2015aug_afr", "1000g2015aug_amr", "1000g2015aug_eas",
              "1000g2015aug_eur", "1000g2015aug_sas"]
KEEP_FUNC = {"exonic", "splicing", "exonic;splicing"}

SOMATIC_PANEL = {
    "TP53": ("Tumour Suppressor", "G1/S Checkpoint & Apoptosis", "Loss of genome stability & apoptosis execution"),
    "CASP8": ("Tumour Suppressor", "Extrinsic Apoptotic Cascade", "Evades death receptor-mediated cell death"),
    "FAT1": ("Tumour Suppressor", "Wnt/beta-catenin & Hippo pathways", "Enhances EMT, invasion, and stemness"),
    "PIK3CA": ("Oncogene", "PI3K / AKT / mTOR Signaling", "Drives cell survival, growth, and metabolism"),
    "NOTCH1": ("Tumour Suppressor", "Squamous Epithelial Differentiation", "Blocks differentiation, retains stemness"),
    "HRAS": ("Oncogene", "RAS / MAPK / ERK Signaling", "Sustained mitogenic growth (tobacco-linked)"),
    "KMT2B": ("Epigenetic Suppressor", "H3K4 Histone Methylation", "Chromatin silencing of lineage markers"),
    "ARID2": ("Epigenetic Suppressor", "SWI/SNF Chromatin Remodeling", "Nucleosome remodeling & transcriptional dysregulation"),
    "EP300": ("Epigenetic Suppressor", "Histone Acetyltransferase (HAT) activity", "Loss of p53 coactivation & transcriptional control"),
    "FBXW7": ("Tumour Suppressor", "Ubiquitin-Proteasome System", "Accumulation of oncogenes (c-Myc, Cyclin E)"),
    "BRCA2": ("Tumour Suppressor", "Homologous Recombination DNA Repair", "Loss of DSB repair, increases genomic instability"),
    "TGFBR2": ("Tumour Suppressor", "Canonical Smad Cytostatic Axis", "Loss of growth arrest & immune evasion"),
    "CDKN2A": ("Tumour Suppressor", "CDK4/6-Rb Cell Cycle Axis", "Unrestricted G1 to S phase transition"),
}
# Separate germline panel kept for version 2 (not used in v1 reports).
GERMLINE_PANEL = {"BRCA2": SOMATIC_PANEL["BRCA2"]}
IGNORE_SYNONYMOUS_FOR_DRIVER = True

VARIANT_TYPE_MAP = {
    "nonsynonymous snv": "Missense (amino-acid change)",
    "synonymous snv": "Synonymous (no amino-acid change)",
    "stopgain": "Stop-gain (truncating)",
    "stoploss": "Stop-loss (extended protein)",
    "startloss": "Start-loss (initiation codon lost)",
    "frameshift deletion": "Frameshift deletion",
    "frameshift insertion": "Frameshift insertion",
    "frameshift substitution": "Frameshift substitution",
    "nonframeshift deletion": "In-frame deletion",
    "nonframeshift insertion": "In-frame insertion",
    "nonframeshift substitution": "In-frame substitution",
}


# --------------------------------------------------------------------------------------
# Helpers for the pipeline
# --------------------------------------------------------------------------------------
def build_env():
    env = os.environ.copy()
    parts = [config.R_BIN, config.BIN, config.ANNOVAR_DIR,
             os.path.dirname(config.MULTIQC), env.get("PATH", "")]
    env["PATH"] = os.pathsep.join(p for p in parts if p)
    env["JAVA_TOOL_OPTIONS"] = "-Xmx%s" % config.JAVA_MAX_HEAP
    env["PORTAL_HOME"] = config.PORTAL_HOME
    return env


def q(p):
    return shlex.quote(str(p))


def vcf_header_ids(vcf, env):
    out = subprocess.run("%s view -h %s" % (q(config.BCFTOOLS), q(vcf)), shell=True, capture_output=True,
                         text=True, env=env).stdout
    info = set(re.findall(r"^##INFO=<ID=([^,>]+)", out, re.M))
    fmt = set(re.findall(r"^##FORMAT=<ID=([^,>]+)", out, re.M))
    return info, fmt


def _unescape(s):
    return s.replace("\\x3b", ";").replace("\\x3d", "=")


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def ad_parts(ad):
    """'r,a1,a2' -> (ref, alt1) ints or ('', '')."""
    try:
        v = [int(x) for x in ad.split(",")]
        return v[0], v[1]
    except (ValueError, IndexError, AttributeError):
        return "", ""


def vaf_from(ref, alt):
    if ref == "" or alt == "":
        return ""
    tot = ref + alt
    return "%.4f" % (alt / tot) if tot else ""


def find_sample_bam(bam_dir, key):
    exact = os.path.join(bam_dir, key + ".sorted.bam")
    if os.path.exists(exact):
        return exact, key
    c = sorted(glob.glob(os.path.join(bam_dir, glob.escape(key) + "_*.sorted.bam")))
    if len(c) == 1:
        return c[0], os.path.basename(c[0])[:-len(".sorted.bam")]
    return None, None


def query_bcftools(vcf, sample, fmt_str, env, logfile, cwd):
    cmd = "%s query -s %s -f %s %s" % (q(config.BCFTOOLS), q(sample), shlex.quote(fmt_str), q(vcf))
    if stop_requested(cwd):
        raise PipelineStopped()
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=env, cwd=cwd)
    if res.returncode != 0:
        log(logfile, "bcftools query failed: %s" % res.stderr[-2000:])
        return None
    return [ln for ln in res.stdout.split("\n") if ln != ""]


def _sample_block(lines_fmt_names, line):
    vals = line.split("\t")
    d = dict(zip(lines_fmt_names, vals))
    ref, alt = ad_parts(d.get("AD", ""))
    return {"GT": d.get("GT", "."), "DP": d.get("DP", "."), "AD_Ref": ref, "AD_Alt": alt,
            "VAF": vaf_from(ref, alt), "SB": d.get("SB", ".")}


def vcf_to_csv(vcf, out_csv, prefix, t_sm, n_sm, env, logfile, cwd):
    """Convert annotated VCF to the annotated CSV. Returns row count or None on failure."""
    info_ids, fmt_ids = vcf_header_ids(vcf, env)
    present_info = [t for t in ANNOT_TAGS + ["FS", "SOR"] if t in info_ids]
    base_fields = ["%CHROM", "%POS", "%REF", "%ALT", "%FILTER"] + ["%INFO/" + t for t in present_info]
    fmt_names = [n for n in ("GT", "DP", "AD", "SB") if n in fmt_ids]
    fmt_part = "[" + "\\t".join("%" + n for n in fmt_names) + "]" if fmt_names else ""
    main_fmt = "\\t".join(base_fields + ([fmt_part] if fmt_part else [])) + "\\n"
    main = query_bcftools(vcf, t_sm, main_fmt, env, logfile, cwd)
    if main is None:
        return None
    normal = None
    if n_sm:
        normal = query_bcftools(vcf, n_sm, fmt_part + "\\n", env, logfile, cwd) if fmt_part else [""] * len(main)
        if normal is None or len(normal) != len(main):
            log(logfile, "WARNING: normal sample query row mismatch for %s" % prefix)
            normal = (normal or [])
            normal += [""] * (len(main) - len(normal))
    ann_cols = ANNOT_TAGS
    block = ["GT", "DP", "AD_Ref", "AD_Alt", "VAF", "SB"]
    if n_sm:
        header = (["SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER"] + ann_cols +
                  ["Tumor_" + b for b in block] + ["Normal_" + b for b in block] + ["FS", "SOR"])
    else:
        header = ["SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER"] + ann_cols + block + ["FS", "SOR"]
    nbase = len(base_fields)
    with open(out_csv, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for i, line in enumerate(main):
            vals = line.split("\t")
            chrom, pos, ref, alt, filt = vals[0], vals[1], vals[2], vals[3], vals[4]
            info = {t: _unescape(vals[5 + k]) if 5 + k < len(vals) else "" for k, t in enumerate(present_info)}
            fmt_vals = "\t".join(vals[nbase:])
            try:
                end = int(pos) + len(ref) - 1
            except ValueError:
                end = pos
            row = [prefix, chrom, pos, end, ref, alt, filt]
            row += [("" if info.get(t, ".") == "." and t in ("FS", "SOR") else info.get(t, "")) for t in ann_cols]
            sb = _sample_block(fmt_names, fmt_vals)
            row += [sb[b] for b in block]
            if n_sm:
                nb = _sample_block(fmt_names, normal[i])
                row += [nb[b] for b in block]
            row += [info.get("FS", ""), info.get("SOR", "")]
            w.writerow(row)
    return len(main)


def filter_annotated_csv(annotated_csv, subset_csv, final_csv, paired):
    with open(annotated_csv, newline="") as fh:
        rd = csv.DictReader(fh)
        fields = rd.fieldnames
        rows = list(rd)
    kept = []
    for r in rows:
        mx = 0.0
        for t in G1000_TAGS:
            v = _num(r.get(t, ""))
            if v is not None and v > mx:
                mx = v
        if mx >= 0.01:
            continue
        kept.append(r)
    with open(subset_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(kept)
    sel = [r for r in kept if (r.get("Func.refGene", "") or "").strip().lower() in KEEP_FUNC]
    vcol = "Tumor_VAF" if paired else "VAF"

    def key(r):
        v = _num(r.get(vcol, ""))
        return (1, 0.0) if v is None else (0, -v)

    sel.sort(key=key)  # stable
    with open(final_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(sel)
    return len(sel)


# --------------------------------------------------------------------------------------
# Coverage / MAPQ for report
# --------------------------------------------------------------------------------------
_COV_LABEL = re.compile(r"(mean\s*(?:coverage|depth)[^0-9\-]{0,40})([0-9]+(?:\.[0-9]+)?)", re.I)
_MQ_LABEL = re.compile(r"(mean\s*(?:mapping\s*quality|mapq)[^0-9\-]{0,40})([0-9]+(?:\.[0-9]+)?)", re.I)


def _parse_mapinsights(mi_dir):
    cov = mq = None
    if not os.path.isdir(mi_dir):
        return None, None
    for root, _, files in os.walk(mi_dir):
        for fn in sorted(files):
            if not fn.lower().endswith((".json", ".tsv", ".csv", ".txt", ".html")):
                continue
            try:
                txt = open(os.path.join(root, fn), encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if fn.lower().endswith(".html"):
                txt = re.sub(r"<[^>]+>", " ", txt)
                txt = re.sub(r"data:image/[^\"' ]+", " ", txt)
            txt = txt.replace('"', " ").replace("\t", " ").replace(",", " ").replace(":", " ")
            if cov is None:
                m = _COV_LABEL.search(txt)
                if m:
                    cov = float(m.group(2))
            if mq is None:
                m = _MQ_LABEL.search(txt)
                if m:
                    mq = float(m.group(2))
            if cov is not None and mq is not None:
                return cov, mq
    return cov, mq


def _sh_float(cmd, env, cwd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=env, cwd=cwd, executable="/bin/bash")
        return float(r.stdout.strip())
    except (ValueError, OSError):
        return None


def sample_qc_metrics(bam, bed, mi_dir, env, cwd, logfile):
    cov, mq = _parse_mapinsights(mi_dir)
    src = "MapInsights"
    if cov is None or mq is None:
        src = "samtools"
        if bed:
            c2 = _sh_float("%s depth -a -b %s %s | awk '{s+=$3;n++} END{if(n)print s/n}'" %
                           (q(config.SAMTOOLS), q(bed), q(bam)), env, cwd)
            m2 = _sh_float("%s view -F 2308 -L %s %s | awk '{s+=$5;n++} END{if(n)print s/n}'" %
                           (q(config.SAMTOOLS), q(bed), q(bam)), env, cwd)
        else:
            c2 = _sh_float("%s coverage %s | awk 'NR>1{l=$3-$2+1;s+=$7*l;n+=l} END{if(n)print s/n}'" %
                           (q(config.SAMTOOLS), q(bam)), env, cwd)
            m2 = _sh_float("%s coverage %s | awk 'NR>1{s+=$9*$4;n+=$4} END{if(n)print s/n}'" %
                           (q(config.SAMTOOLS), q(bam)), env, cwd)
        cov = cov if cov is not None else c2
        mq = mq if mq is not None else m2
    log(logfile, "QC metrics for %s from %s: coverage=%s MAPQ=%s" % (os.path.basename(bam), src, cov, mq))
    return cov, mq


# --------------------------------------------------------------------------------------
# MANE and transcript handling
# --------------------------------------------------------------------------------------
def load_mane(path):
    """Return dict base RefSeq accession -> MANE status, or None if file missing."""
    if not path or not os.path.exists(path):
        return None
    op = gzip.open if path.endswith(".gz") else open
    mane = {}
    try:
        with op(path, "rt", encoding="utf-8", errors="replace") as fh:
            header = None
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                if header is None:
                    header = [h.lstrip("#") for h in line.split("\t")]
                    if "RefSeq_nuc" not in header or "MANE_status" not in header:
                        return {}
                    i_nm, i_st = header.index("RefSeq_nuc"), header.index("MANE_status")
                    continue
                c = line.split("\t")
                if len(c) > max(i_nm, i_st):
                    mane[c[i_nm].split(".")[0]] = c[i_st]
    except Exception:
        return {}
    return mane


def transcripts_for(row):
    """List of dicts: gene, nm, c, p from AAChange.refGene or GeneDetail.refGene."""
    out = []
    aa = (row.get("AAChange.refGene") or "").strip()
    if aa and aa != ".":
        for item in aa.split(","):
            f = item.split(":")
            if len(f) >= 4 and f[1].startswith(("NM_", "NR_")):
                out.append({"gene": f[0], "nm": f[1], "c": f[3] if len(f) > 3 else "",
                            "p": f[4] if len(f) > 4 else ""})
    if not out:
        gd = (row.get("GeneDetail.refGene") or "").strip()
        gene = (row.get("Gene.refGene") or "").split(";")[0].split(",")[0]
        if gd and gd != ".":
            for item in re.split(r"[;,]", gd):
                f = item.split(":")
                if len(f) >= 3 and f[0].startswith(("NM_", "NR_")):
                    out.append({"gene": gene, "nm": f[0], "c": f[2], "p": ""})
    return out


def pick_transcript(trs, gene, mane):
    cand = [t for t in trs if t["gene"] == gene] or trs
    if not cand:
        return None, "", "", ""
    if mane is None:
        t = cand[0]
        return t, t["nm"], "MANE file missing", ""
    def rank(t):
        st = mane.get(t["nm"].split(".")[0])
        return 0 if st == "MANE Select" else 1 if st == "MANE Plus Clinical" else 2
    best = sorted(cand, key=rank)[0]
    r = rank(best)
    label = "MANE Select" if r == 0 else "MANE Plus Clinical" if r == 1 else "non-MANE"
    return best, best["nm"], label, ""


def variant_type_words(row):
    func = (row.get("Func.refGene") or "").strip().lower()
    ex = (row.get("ExonicFunc.refGene") or "").strip().lower()
    base = VARIANT_TYPE_MAP.get(ex, ex.capitalize() if ex and ex != "." else "")
    if "splicing" in func:
        return (base + " + splice-site") if base else "Splice-site variant"
    return base or "Variant"


def row_genes(row, trs):
    genes = []
    for t in trs:
        if t["gene"] not in genes:
            genes.append(t["gene"])
    for g in re.split(r"[;,]", row.get("Gene.refGene") or ""):
        g = g.strip()
        if g and g != "." and g not in genes:
            genes.append(g)
    return genes


# --------------------------------------------------------------------------------------
# Patient PDF
# --------------------------------------------------------------------------------------
def lookup_patient(patients, bam_id):
    if bam_id in patients:
        return bam_id, patients[bam_id]
    best = None
    for sid in patients:
        if bam_id.startswith(sid + "_") and (best is None or len(sid) > len(best)):
            best = sid
    if best:
        return best, patients[best]
    return None, None


def build_patient_pdf(pdf_path, ctx):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import (LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
                                    KeepTogether)

    navy = colors.HexColor("#0b3c5d")
    red = colors.HexColor("#b3261e")
    green = colors.HexColor("#1b7f3b")
    lightred = colors.HexColor("#fde8e7")
    grey = colors.HexColor("#d9e0e6")

    footer_text = ("OraRaksha | Sample %s | Automatically generated; to be reviewed by a qualified professional."
                   % ctx["sample_id"])

    class NumberedCanvas(canvas.Canvas):
        def __init__(self, *a, **k):
            canvas.Canvas.__init__(self, *a, **k)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for st in self._saved:
                self.__dict__.update(st)
                self.setFont("Helvetica", 7)
                self.setFillColor(colors.HexColor("#555555"))
                self.drawString(15 * mm, 9 * mm, footer_text)
                self.drawRightString(A4[0] - 15 * mm, 9 * mm, "Page %d of %d" % (self._pageNumber, total))
                canvas.Canvas.showPage(self)
            canvas.Canvas.save(self)

    ss = getSampleStyleSheet()
    H = ParagraphStyle("H", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=22, textColor=navy,
                       alignment=0, spaceAfter=0)
    SUB = ParagraphStyle("SUB", parent=ss["Normal"], fontName="Helvetica", fontSize=10, textColor=colors.HexColor("#444444"))
    H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=navy,
                        spaceBefore=10, spaceAfter=4)
    N = ParagraphStyle("N", parent=ss["Normal"], fontName="Helvetica", fontSize=9, leading=12)
    S = ParagraphStyle("S", parent=N, fontSize=7.5, leading=9.5)
    SB = ParagraphStyle("SB", parent=S, fontName="Helvetica-Bold", textColor=colors.white)
    NB = ParagraphStyle("NB", parent=N, fontName="Helvetica-Bold")

    def esc(x):
        return (str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    story = []
    story.append(Paragraph("OraRaksha", H))
    story.append(Paragraph("Targeted sequencing - patient variant report", SUB))
    story.append(Spacer(1, 8))

    positive = bool(ctx["driver_hits"])
    res_para = Paragraph('<font color="%s"><b>%s</b></font>' % ("#b3261e" if positive else "#1b7f3b",
                                                               "POSITIVE" if positive else "NEGATIVE"), N)
    info = [["Patient name", esc(ctx["patient_name"])], ["Sample ID", esc(ctx["sample_id"])]]
    if ctx["paired"]:
        info.append(["Matched normal", esc(ctx["normal_label"])])
    info.append(["Project / analysis", esc("%s / %s" % (ctx["project_name"], ctx["analysis_label"]))])
    info.append(["Report date", datetime.now().strftime("%Y-%m-%d")])
    info.append(["Result", res_para])
    t = Table([[Paragraph("<b>%s</b>" % a, N), b if not isinstance(b, str) else Paragraph(b, N)] for a, b in info],
              colWidths=[45 * mm, 135 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, grey), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3f7")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(t)

    # Sequencing quality
    story.append(Paragraph("Sequencing quality", H2))

    def fmt(v, suffix=""):
        return "n/a" if v is None else ("%.1f%s" % (v, suffix))

    if ctx["paired"]:
        qrows = [[Paragraph("<b>Sample</b>", N), Paragraph("<b>Role</b>", N),
                  Paragraph("<b>Mean coverage</b>", N), Paragraph("<b>Mean mapping quality</b>", N)],
                 [Paragraph(esc(ctx["sample_id"]), N), "Tumor", fmt(ctx["t_cov"], "x"), fmt(ctx["t_mq"])],
                 [Paragraph(esc(ctx["normal_label"]), N), "Normal", fmt(ctx["n_cov"], "x"), fmt(ctx["n_mq"])]]
        qt = Table(qrows, colWidths=[55 * mm, 30 * mm, 45 * mm, 50 * mm])
    else:
        qrows = [[Paragraph("<b>Mean coverage</b>", N), Paragraph("<b>Mean mapping quality</b>", N)],
                 [fmt(ctx["t_cov"], "x"), fmt(ctx["t_mq"])]]
        qt = Table(qrows, colWidths=[90 * mm, 90 * mm])
    qt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef3f7"))]))
    story.append(qt)
    story.append(Spacer(1, 3))
    story.append(Paragraph("Coverage is the average number of times each targeted base was read; mapping quality "
                           "(higher is better) shows how confidently reads were placed on the genome.", S))

    # Driver gene findings
    story.append(Paragraph("Driver gene findings", H2))
    if ctx["driver_hits"]:
        rows = [[Paragraph(h, SB) for h in ("Gene", "Variant found", "Primary class", "Key biological pathway",
                                           "Functional impact in OSCC")]]
        for gene, vars_ in ctx["driver_hits"].items():
            cls, path, imp = SOMATIC_PANEL[gene]
            vtxt = "<br/>".join(esc("#%d: %s / %s" % (n, c or "-", p or "-")) for n, c, p in vars_)
            rows.append([Paragraph("<b>%s</b>" % esc(gene), S), Paragraph(vtxt, S), Paragraph(esc(cls), S),
                         Paragraph(esc(path), S), Paragraph(esc(imp), S)])
        dt = LongTable(rows, colWidths=[18 * mm, 45 * mm, 28 * mm, 42 * mm, 47 * mm], repeatRows=1)
        dt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), red), ("GRID", (0, 0), (-1, -1), 0.4, grey),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, lightred])]))
        story.append(dt)
    else:
        story.append(Paragraph("No variant was detected in the driver genes assessed.", N))

    # Variants
    var = ctx["variants"]
    story.append(Paragraph("Variants reported (%d)" % len(var), H2))
    story.append(Paragraph("Rare exonic and splice-site variants that passed the quality filters, ordered by allele "
                           "fraction. Driver genes are highlighted.", S))
    story.append(Spacer(1, 4))
    if var:
        # Table A
        hdr = [Paragraph(h, SB) for h in ("#", "Gene", "Transcript (MANE)", "Coding change", "Protein change", "Variant type")]
        rowsA = [hdr]
        shade = []
        for i, v in enumerate(var, start=1):
            gene_txt = esc(v["gene"]) + ('<br/><font color="#b3261e"><b>DRIVER GENE</b></font>' if v["driver"] else "")
            rowsA.append([Paragraph(str(i), S), Paragraph(gene_txt, S),
                          Paragraph("%s<br/><i>%s</i>" % (esc(v["nm"] or "-"), esc(v["mane"])), S),
                          Paragraph(esc(v["c"] or "-"), S), Paragraph(esc(v["p"] or "-"), S),
                          Paragraph(esc(v["vtype"]), S)])
            if v["driver"]:
                shade.append(("BACKGROUND", (0, i), (-1, i), lightred))
        ta = LongTable(rowsA, colWidths=[8 * mm, 24 * mm, 38 * mm, 36 * mm, 36 * mm, 38 * mm], repeatRows=1)
        ta.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grey),
                                ("VALIGN", (0, 0), (-1, -1), "TOP")] + shade))
        story.append(ta)
        story.append(Spacer(1, 8))
        # Table B
        if ctx["paired"]:
            heads = ("#", "Gene", "Chr", "Start", "End", "Ref", "Alt", "Tumor VAF", "Tumor depth", "Normal VAF", "Normal depth")
            widths = [7, 19, 11, 22, 22, 17, 17, 16, 16, 16, 17]
        else:
            heads = ("#", "Gene", "Chr", "Start", "End", "Ref", "Alt", "VAF", "Depth")
            widths = [8, 24, 14, 28, 28, 24, 24, 15, 15]
        rowsB = [[Paragraph(h, SB) for h in heads]]
        shade = []
        for i, v in enumerate(var, start=1):
            cells = [str(i), v["gene"], v["chr"], v["start"], v["end"], v["ref"], v["alt"]]
            if ctx["paired"]:
                cells += [v["t_vaf"], v["t_dp"], v["n_vaf"], v["n_dp"]]
            else:
                cells += [v["t_vaf"], v["t_dp"]]
            if v["driver"]:
                cells[1] = esc(v["gene"]) + '<br/><font color="#b3261e"><b>DRIVER GENE</b></font>'
                shade.append(("BACKGROUND", (0, i), (-1, i), lightred))
                rowsB.append([Paragraph(c if k == 1 else esc(c), S) for k, c in enumerate(cells)])
            else:
                rowsB.append([Paragraph(esc(c), S) for c in cells])
        tb = LongTable(rowsB, colWidths=[w * mm for w in widths], repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grey),
                                ("VALIGN", (0, 0), (-1, -1), "TOP")] + shade))
        story.append(tb)
    else:
        story.append(Paragraph("No rare exonic or splice-site variants were reported.", N))

    # Conclusion
    story.append(Spacer(1, 10))
    if positive:
        parts = []
        for gene, vars_ in ctx["driver_hits"].items():
            parts.append("%s (%s)" % (gene, "; ".join((c or p or "variant") for _, c, p in vars_)))
        head = "POSITIVE: driver gene alteration(s) detected"
        body = ("Alteration(s) were found in: %s. This finding does not by itself establish a diagnosis and must be "
                "interpreted by a qualified professional together with clinical and pathological information." % esc("; ".join(parts)))
        col, bg = red, lightred
    else:
        head = "NEGATIVE: no driver gene alteration detected"
        body = ("No alteration was detected in the driver genes assessed. A negative result does not exclude cancer; "
                "it must be interpreted together with clinical and pathological findings.")
        col, bg = green, colors.HexColor("#e6f4ea")
    box = Table([[Paragraph('<font color="%s"><b>%s</b></font>' % (col.hexval().replace("0x", "#"), head), NB)],
                 [Paragraph(body, N)]], colWidths=[180 * mm])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, col), ("BACKGROUND", (0, 0), (-1, -1), bg),
                             ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8)]))
    story.append(KeepTogether([box]))

    doc = SimpleDocTemplate(pdf_path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=18 * mm,
                            title="OraRaksha report %s" % ctx["sample_id"], author="OraRaksha")
    doc.build(story, canvasmaker=NumberedCanvas)


def make_report(entry, paired, project, project_dir, bed, env, logfile, patients, mane, mi_root, bam_dir, out_dir):
    prefix = entry["prefix"]
    final_csv = os.path.join(project_dir, "annovar", prefix + FINAL_SUFFIX)
    if not os.path.exists(final_csv):
        log(logfile, "WARNING: no final CSV for %s; report skipped" % prefix)
        return False
    with open(final_csv, newline="") as fh:
        rows = list(csv.DictReader(fh))
    variants = []
    driver_hits = {}
    for r in rows:
        trs = transcripts_for(r)
        genes = row_genes(r, trs)
        panel = [g for g in genes if g in SOMATIC_PANEL]
        gene = panel[0] if panel else (genes[0] if genes else "-")
        tr, nm, label, _ = pick_transcript(trs, gene, mane)
        ex = (r.get("ExonicFunc.refGene") or "").strip().lower()
        syn = ex == "synonymous snv"
        driver = bool(panel) and not (IGNORE_SYNONYMOUS_FOR_DRIVER and syn)
        v = {"gene": gene, "nm": nm, "mane": label, "c": tr["c"] if tr else "", "p": tr["p"] if tr else "",
             "vtype": variant_type_words(r), "driver": driver, "chr": r.get("Chr", ""), "start": r.get("Start", ""),
             "end": r.get("End", ""), "ref": r.get("Ref", ""), "alt": r.get("Alt", "")}
        if paired:
            v.update({"t_vaf": r.get("Tumor_VAF", ""), "t_dp": r.get("Tumor_DP", ""),
                      "n_vaf": r.get("Normal_VAF", ""), "n_dp": r.get("Normal_DP", "")})
        else:
            v.update({"t_vaf": r.get("VAF", ""), "t_dp": r.get("DP", "")})
        variants.append(v)
        if driver:
            driver_hits.setdefault(gene, []).append((len(variants), v["c"], v["p"]))
    bam_t = os.path.join(bam_dir, entry["query_sample"] + ".sorted.bam")
    t_cov, t_mq = sample_qc_metrics(bam_t, bed, os.path.join(mi_root, entry["query_sample"]), env, project_dir, logfile)
    n_cov = n_mq = None
    if paired and entry.get("normal_bam"):
        n_cov, n_mq = sample_qc_metrics(entry["normal_bam"], bed,
                                        os.path.join(mi_root, entry["normal"]), env, project_dir, logfile)
    sid, pname = lookup_patient(patients, entry["query_sample"])
    if sid is None and entry["prefix"] != entry["query_sample"]:
        sid, pname = lookup_patient(patients, entry["prefix"])
    ctx = {"sample_id": sid or prefix, "patient_name": pname or "Not provided", "paired": paired,
           "normal_label": entry.get("normal_label") or entry.get("normal") or "",
           "project_name": project["name"] or "", "analysis_label":
               {"somatic_paired": "Somatic, tumor + matched normal", "somatic_tumoronly": "Somatic, tumor-only",
                "germline": "Germline"}.get(project["analysis_mode"], project["analysis_mode"] or ""),
           "t_cov": t_cov, "t_mq": t_mq, "n_cov": n_cov, "n_mq": n_mq,
           "variants": variants, "driver_hits": driver_hits}
    build_patient_pdf(os.path.join(out_dir, prefix + "_report.pdf"), ctx)
    return True


# --------------------------------------------------------------------------------------
# MapInsights helpers
# --------------------------------------------------------------------------------------
def embed_pngs_in_html(html_path):
    try:
        txt = open(html_path, encoding="utf-8", errors="replace").read()
    except OSError:
        return
    base = os.path.dirname(html_path)

    def repl(m):
        quote, rel = m.group(2), m.group(3)
        if rel.startswith(("data:", "http:", "https:")):
            return m.group(0)
        p = os.path.normpath(os.path.join(base, rel))
        if os.path.exists(p):
            b64 = base64.b64encode(open(p, "rb").read()).decode()
            return "%ssrc=%sdata:image/png;base64,%s%s" % (m.group(1), quote, b64, quote)
        return m.group(0)

    new = re.sub(r"(\s)src=(['\"])([^'\"]+\.png)\2", repl, txt)
    if new != txt:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(new)


# --------------------------------------------------------------------------------------
# The pipeline task
# --------------------------------------------------------------------------------------
def _set_stage(pid, logfile, name):
    db_update_project(pid, stage=name, status="running")
    log(logfile, "=== STAGE: %s ===" % name)


def _check_tools(logfile):
    need = {"fastqc": config.FASTQC, "multiqc": config.MULTIQC, "bwa": config.BWA, "samtools": config.SAMTOOLS,
            "bcftools": config.BCFTOOLS, "gatk": config.GATK, "reference genome": config.REF_GENOME,
            "gnomAD VCF": config.GNOMAD_VCF, "table_annovar.pl": config.ANNOVAR_TABLE}
    missing = [k for k, v in need.items() if not os.path.exists(v)]
    for k in missing:
        log(logfile, "ERROR: required tool/resource missing: %s" % k)
    return missing


@celery.task(name="tasks.run_project_pipeline")
def run_project_pipeline(project_id):
    proj = db_get_project(project_id)
    if not proj or proj["status"] not in ("queued", "running"):
        return {"status": "skipped"}
    project_dir = proj["directory"]
    logfile = os.path.join(project_dir, "pipeline.log")
    try:
        return _run_pipeline(proj, project_dir, logfile)
    except PipelineStopped:
        log(logfile, "Analysis stopped by user request.")
        kill_running_commands(project_dir)
        reset_project_outputs(project_dir)
        clear_stop(project_dir)
        db_update_project(project_id, status="created", stage=None, error_message=None)
        return {"status": "stopped"}
    except Exception as e:  # noqa
        import traceback
        log(logfile, "EXCEPTION: %s\n%s" % (e, traceback.format_exc()))
        db_update_project(project_id, status="error", error_message=str(e)[:2000])
        raise


def _run_pipeline(proj, project_dir, logfile):
    pid = proj["id"]
    mode = proj["analysis_mode"]
    paired_mode = mode == "somatic_paired"
    env = build_env()
    T = str(config.THREADS)
    log(logfile, "Pipeline started for project %s (%s)" % (pid, mode))
    try:
        import reportlab  # noqa
        log(logfile, "reportlab available: %s" % reportlab.Version)
    except ImportError:
        log(logfile, "WARNING: reportlab is not importable; PDF reports will be skipped "
                     "(install with: env/main/bin/pip install reportlab)")
    missing = _check_tools(logfile)
    if missing:
        db_update_project(pid, status="error", error_message="Missing required tools or reference files: " + ", ".join(missing))
        raise RuntimeError("Missing required tools or reference files: " + ", ".join(missing))

    d = {n: os.path.join(project_dir, n) for n in
         ("fastqc", "multiqc", "trimmed", "bams", "mapinsights", "variants", "annovar", "reports")}
    for n in ("mapinsights", "variants", "annovar", "reports"):
        shutil.rmtree(d[n], ignore_errors=True)
    for p in d.values():
        os.makedirs(p, exist_ok=True)

    bed = None
    if proj.get("bed_file"):
        cand = proj["bed_file"] if os.path.isabs(proj["bed_file"]) else os.path.join(project_dir, proj["bed_file"])
        if os.path.exists(cand):
            bed = cand
    if not bed:
        beds = sorted(glob.glob(os.path.join(project_dir, "*.bed")))
        bed = beds[0] if beds else None
    bed_option = "-L %s" % q(bed) if bed else ""
    log(logfile, "BED file: %s" % (bed or "none"))

    fastqs = list_fastqs(project_dir)
    if not fastqs:
        raise RuntimeError("No FASTQ files found in the project.")

    # 1 FastQC
    _set_stage(pid, logfile, "fastqc")
    for fq in fastqs:
        rc = run_cmd_log("%s -t %s -o %s %s" % (q(config.FASTQC), T, q(d["fastqc"]), q(fq)), project_dir, logfile, env)
        if rc != 0:
            raise RuntimeError("FastQC failed for %s" % os.path.basename(fq))

    # 2 MultiQC
    _set_stage(pid, logfile, "multiqc")
    rc = run_cmd_log("%s %s -o %s --force" % (q(config.MULTIQC), q(d["fastqc"]), q(d["multiqc"])), project_dir, logfile, env)
    if rc != 0:
        log(logfile, "WARNING: MultiQC failed (continuing)")

    # 3 Trimming
    _set_stage(pid, logfile, "trimming")
    pairs, singles = detect_pairs(fastqs)
    heap = config.JAVA_MAX_HEAP
    adapters = config.TRIMMOMATIC_ADAPTERS or ""
    if config.TRIMMOMATIC_JAR:
        trim = "java -Xmx%s -jar %s" % (heap, q(config.TRIMMOMATIC_JAR))
    else:
        trim = q(config.TRIMMOMATIC)
    illum = "ILLUMINACLIP:%s:2:30:10 " % adapters if adapters else ""
    for r1, r2 in pairs:
        sid = pair_sample_id(r1)
        o = lambda s: q(os.path.join(d["trimmed"], "%s_%s" % (sid, s)))
        cmd = ("%s PE -threads %s -phred33 %s %s %s %s %s %s %sSLIDINGWINDOW:4:20 MINLEN:36" %
               (trim, T, q(r1), q(r2), o("R1_paired.fastq.gz"), o("R1_unpaired.fastq.gz"),
                o("R2_paired.fastq.gz"), o("R2_unpaired.fastq.gz"), illum))
        if run_cmd_log(cmd, project_dir, logfile, env) != 0:
            raise RuntimeError("Trimmomatic failed for %s" % sid)
    for s in singles:
        sid = os.path.basename(s).split(".")[0]
        out = os.path.join(d["trimmed"], "%s_R1_single.fastq.gz" % sid)
        cmd = "%s SE -threads %s -phred33 %s %s %sSLIDINGWINDOW:4:20 MINLEN:36" % (trim, T, q(s), q(out), illum)
        if run_cmd_log(cmd, project_dir, logfile, env) != 0:
            raise RuntimeError("Trimmomatic failed for %s" % sid)
        log(logfile, "NOTE: %s is single-end; only paired-end data is aligned in this version." % os.path.basename(s))

    # 4 Alignment
    _set_stage(pid, logfile, "alignment")
    for r1p in sorted(glob.glob(os.path.join(d["trimmed"], "*_R1_paired.fastq.gz"))):
        sid = os.path.basename(r1p)[:-len("_R1_paired.fastq.gz")]
        r2p = r1p.replace("_R1_paired.fastq.gz", "_R2_paired.fastq.gz")
        bam = os.path.join(d["bams"], sid + ".sorted.bam")
        cmd = ("%s mem -t %s -R '@RG\\tID:%s\\tSM:%s\\tPL:ILLUMINA' %s %s %s | %s sort -@ %s -o %s -" %
               (q(config.BWA), T, sid, sid, q(config.REF_GENOME), q(r1p), q(r2p), q(config.SAMTOOLS), T, q(bam)))
        if run_cmd_log("set -o pipefail; " + cmd, project_dir, logfile, env) != 0:
            raise RuntimeError("Alignment failed for %s" % sid)
        if run_cmd_log("%s index -@ %s %s" % (q(config.SAMTOOLS), T, q(bam)), project_dir, logfile, env) != 0:
            raise RuntimeError("BAM indexing failed for %s" % sid)
    bams = sorted(glob.glob(os.path.join(d["bams"], "*.sorted.bam")))
    if not bams:
        raise RuntimeError("No BAM files were produced (are the FASTQ files paired-end?).")

    # 5 QC (non-fatal)
    _set_stage(pid, logfile, "qc")
    if not os.path.exists(config.MAPINSIGHTS):
        log(logfile, "WARNING: MapInsights binary not found; post-alignment QC skipped.")
    else:
        qenv = dict(env)
        qenv["PATH"] = os.pathsep.join([config.R_BIN, env["PATH"]])
        rs = os.path.join(config.R_BIN, "Rscript")
        if os.path.exists(rs):
            res = subprocess.run([rs, "-e", "for(p in c('ggplot2','ggdendro','gridExtra')) cat(p, requireNamespace(p, quietly=TRUE), '\\n')"],
                                 capture_output=True, text=True, env=qenv)
            for ln in res.stdout.splitlines():
                if ln.strip().endswith("FALSE"):
                    log(logfile, "WARNING: R package missing: %s" % ln.split()[0])
        else:
            log(logfile, "WARNING: Rscript not found in env/rplots; MapInsights plots may be missing.")
        for bam in bams:
            sid = os.path.basename(bam)[:-len(".sorted.bam")]
            odir = os.path.join(d["mapinsights"], sid)
            os.makedirs(odir, exist_ok=True)
            cmd = "%s bamqc -r %s %s -o %s/ -i %s" % (
                q(config.MAPINSIGHTS), q(config.REF_GENOME), ("-b %s" % q(bed)) if bed else "", q(odir), q(bam))
            rc = run_cmd_log(cmd, project_dir, logfile, qenv)
            if rc != 0:
                log(logfile, "WARNING: MapInsights failed for %s" % sid)
                continue
            try:
                for root, _, files in os.walk(odir):
                    for fn in files:
                        if fn.lower().endswith(".html"):
                            embed_pngs_in_html(os.path.join(root, fn))
                shutil.make_archive(os.path.join(d["mapinsights"], sid + "_mapinsights_qc"), "zip", odir)
            except Exception as e:  # noqa
                log(logfile, "WARNING: packaging MapInsights output failed for %s: %s" % (sid, e))

    # 6 Calling
    _set_stage(pid, logfile, "calling")
    bed_l = bed_option
    entries = []
    gn = q(config.GNOMAD_VCF)
    ref = q(config.REF_GENOME)
    var_dir = d["variants"]

    def calling_step(cmds, what):
        for c in cmds:
            if run_cmd_log(c, project_dir, logfile, env) != 0:
                log(logfile, "WARNING: %s failed; skipping this sample" % what)
                return False
        return True

    if mode == "somatic_tumoronly":
        for bam in bams:
            sid = os.path.basename(bam)[:-len(".sorted.bam")]
            pre = os.path.join(var_dir, sid + ".tumoronly")
            ok = calling_step([
                "%s Mutect2 -R %s -I %s -tumor %s --germline-resource %s --native-pair-hmm-threads %s %s -O %s" %
                (q(config.GATK), ref, q(bam), q(sid), gn, T, bed_l, q(pre + ".unfiltered.vcf.gz")),
                "%s FilterMutectCalls -R %s -V %s -O %s" % (q(config.GATK), ref, q(pre + ".unfiltered.vcf.gz"), q(pre + ".filtered.vcf.gz")),
                "%s filter -i %s -O z -o %s %s" % (q(config.BCFTOOLS), shlex.quote(TUMORONLY), q(pre + ".filtered_manual.vcf.gz"), q(pre + ".filtered.vcf.gz")),
                "%s index -t %s" % (q(config.BCFTOOLS), q(pre + ".filtered_manual.vcf.gz"))], sid)
            if ok:
                entries.append({"prefix": sid, "vcf": pre + ".filtered_manual.vcf.gz", "query_sample": sid, "bam": bam,
                                "normal": None, "normal_label": None, "normal_bam": None})
    elif mode == "somatic_paired":
        rows = read_rows(os.path.join(project_dir, "samplesheet.tsv"), ("tumor_id", "normal_id"))
        if not rows:
            raise RuntimeError("samplesheet.tsv is missing or invalid.")
        for tid, nid in rows:
            tbam, tsm = find_sample_bam(d["bams"], tid)
            nbam, nsm = find_sample_bam(d["bams"], nid)
            if not tbam or not nbam:
                log(logfile, "WARNING: pair %s / %s skipped (BAM not found or ambiguous)" % (tid, nid))
                continue
            pre = os.path.join(var_dir, tid + ".paired")
            ok = calling_step([
                "%s Mutect2 -R %s -I %s -tumor %s -I %s -normal %s --germline-resource %s --native-pair-hmm-threads %s %s -O %s" %
                (q(config.GATK), ref, q(tbam), q(tsm), q(nbam), q(nsm), gn, T, bed_l, q(pre + ".unfiltered.vcf.gz")),
                "%s FilterMutectCalls -R %s -V %s -O %s" % (q(config.GATK), ref, q(pre + ".unfiltered.vcf.gz"), q(pre + ".filtered.vcf.gz")),
                "%s filter -i %s -O z -o %s %s" % (q(config.BCFTOOLS), shlex.quote(PAIRED), q(pre + ".filtered_manual.vcf.gz"), q(pre + ".filtered.vcf.gz")),
                "%s index -t %s" % (q(config.BCFTOOLS), q(pre + ".filtered_manual.vcf.gz"))], tid)
            if ok:
                entries.append({"prefix": tid, "vcf": pre + ".filtered_manual.vcf.gz", "query_sample": tsm, "bam": tbam,
                                "normal": nsm, "normal_label": nid, "normal_bam": nbam})
    elif mode == "germline":  # kept for version 2; not selectable in the portal
        for bam in bams:
            sid = os.path.basename(bam)[:-len(".sorted.bam")]
            pre = os.path.join(var_dir, sid + ".germline")
            ok = calling_step([
                "%s HaplotypeCaller -R %s -I %s %s -O %s" % (q(config.GATK), ref, q(bam), bed_l, q(pre + ".raw.vcf.gz")),
                "%s VariantFiltration -R %s -V %s -O %s --filter-name FS60 --filter-expression 'FS > 60.0' "
                "--filter-name SOR3 --filter-expression 'SOR > 3.0'" % (q(config.GATK), ref, q(pre + ".raw.vcf.gz"), q(pre + ".flagged.vcf.gz")),
                "%s view -f PASS -m2 -M2 -O z -o %s %s" % (q(config.BCFTOOLS), q(pre + ".pass.vcf.gz"), q(pre + ".flagged.vcf.gz")),
                "%s filter -i %s -O z -o %s %s" % (q(config.BCFTOOLS), shlex.quote(GERMLINE), q(pre + ".filtered_manual.vcf.gz"), q(pre + ".pass.vcf.gz")),
                "%s index -t %s" % (q(config.BCFTOOLS), q(pre + ".filtered_manual.vcf.gz"))], sid)
            if ok:
                entries.append({"prefix": sid, "vcf": pre + ".filtered_manual.vcf.gz", "query_sample": sid, "bam": bam,
                                "normal": None, "normal_label": None, "normal_bam": None})
    else:
        raise RuntimeError("Unknown analysis mode: %s" % mode)
    if not entries:
        raise RuntimeError("Variant calling produced no usable results. See the pipeline log.")

    # 7 Annotation
    _set_stage(pid, logfile, "annotation")
    patients = {a: b for a, b in read_rows(os.path.join(project_dir, "patients.tsv"), ("sample_id", "patient_name"))}
    mane = load_mane(config.MANE_FILE)
    if mane is None:
        log(logfile, "WARNING: MANE summary file not found; transcripts will be labelled 'MANE file missing'.")
    for e in entries:
        prefix = e["prefix"]
        try:
            a_in = os.path.join(d["annovar"], prefix + ".annovar_in.vcf")
            if mode == "germline":
                cmd = "%s annotate -x INFO/AC,INFO/AF,INFO/AN -O v -o %s %s" % (q(config.BCFTOOLS), q(a_in), q(e["vcf"]))
            else:
                cmd = "%s view -O v -o %s %s" % (q(config.BCFTOOLS), q(a_in), q(e["vcf"]))
            if run_cmd_log(cmd, project_dir, logfile, env) != 0:
                raise RuntimeError("bcftools could not prepare the VCF")
            out_prefix = os.path.join(d["annovar"], prefix + "_annotated")
            cmd = ("perl %s %s %s -buildver hg38 -out %s -protocol %s -operation %s -nastring . -vcfinput -polish -remove" %
                   (q(config.ANNOVAR_TABLE), q(a_in), q(config.ANNOVAR_DB), q(out_prefix), ANNOVAR_PROTOCOL, ANNOVAR_OPERATION))
            rc = run_cmd_log(cmd, project_dir, logfile, env)
            ann_vcf = out_prefix + ".hg38_multianno.vcf"
            if rc != 0 or not os.path.exists(ann_vcf):
                raise RuntimeError("ANNOVAR failed")
            try:
                os.remove(a_in)
            except OSError:
                pass
            ann_csv = os.path.join(d["annovar"], prefix + "_annotated.csv")
            n = vcf_to_csv(ann_vcf, ann_csv, prefix, e["query_sample"], e["normal"], env, logfile, project_dir)
            if n is None:
                raise RuntimeError("VCF to CSV conversion failed")
            subset = os.path.join(d["annovar"], prefix + SUBSET_SUFFIX)
            final = os.path.join(d["annovar"], prefix + FINAL_SUFFIX)
            kept = filter_annotated_csv(ann_csv, subset, final, bool(e["normal"]))
            log(logfile, "%s: %d annotated variants, %d exonic/splicing rare variants" % (prefix, n, kept))
        except PipelineStopped:
            raise
        except Exception as ex:  # noqa
            log(logfile, "WARNING: annotation failed for %s: %s" % (prefix, ex))
            continue
        # Report (never fatal)
        try:
            make_report(e, bool(e["normal"]), proj, project_dir, bed, env, logfile, patients, mane,
                        d["mapinsights"], d["bams"], d["reports"])
        except ImportError:
            log(logfile, "WARNING: reportlab missing; PDF skipped. Install with: env/main/bin/pip install reportlab")
        except Exception as ex:  # noqa
            log(logfile, "WARNING: PDF report failed for %s: %s" % (prefix, ex))

    db_update_project(pid, status="finished", stage="done", error_message=None)
    log(logfile, "Pipeline finished.")
    clear_stop(project_dir)
    return {"status": "finished"}
