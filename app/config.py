"""OraRaksha configuration. All paths are derived from the package folder."""
import glob
import hashlib
import hmac
import os

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = APP_DIR
PORTAL_HOME = os.environ.get("PORTAL_HOME") or os.path.dirname(APP_DIR)
DATA_DIR = os.environ.get("ORARAKSHA_DATA_DIR") or os.path.join(PORTAL_HOME, "data")
MEDIA_ROOT = os.environ.get("MEDIA_ROOT") or os.path.join(DATA_DIR, "projects")
PORTAL_NAME = "OraRaksha"

_raw_base = os.environ.get("PORTAL_BASE_PATH", "/oraraksha").strip()
if _raw_base in ("", "/"):
    BASE_PATH = ""
else:
    BASE_PATH = "/" + _raw_base.strip("/")

SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() in ("1", "true", "yes")

# ---- Admin (password stored ONLY as a PBKDF2 hash) -------------------------
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME") or "Admin"
ADMIN_PASSWORD_HASH = (
    os.environ.get("ADMIN_PASSWORD_HASH")
    or "pbkdf2_sha256$200000$bd73a3db92cfa2cef046bc567c140b5e$16c27d81b1a45200f42a3177a21ccad89bfeb7302a8c1e68ff5e3759bbf4a966"
)


def verify_admin_password(pw):
    try:
        scheme, iters, salt, digest = ADMIN_PASSWORD_HASH.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", (pw or "").encode("utf-8"),
                                   salt.encode("utf-8"), int(iters)).hex()
        return hmac.compare_digest(calc, digest)
    except Exception:
        return False


# ---- Environments ------------------------------------------------------------
ENV_DIR = os.environ.get("ORARAKSHA_ENV_DIR") or os.path.join(PORTAL_HOME, "env")
ENV_MAIN = os.path.join(ENV_DIR, "main")
ENV_MULTIQC = os.path.join(ENV_DIR, "multiqc")
ENV_R = os.path.join(ENV_DIR, "rplots")
BIN = os.path.join(ENV_MAIN, "bin")
CONDA_ROOT = ENV_MAIN

# ---- Reference resources -------------------------------------------------------
RES = os.environ.get("ORARAKSHA_RES_DIR") or os.path.join(PORTAL_HOME, "resources")
REF_GENOME = os.path.join(RES, "hg38", "GRCh38.p14.genome.fa")
GNOMAD_VCF = os.path.join(RES, "hg38", "af-only-gnomad.hg38.vcf.gz")


def _newest(pattern):
    found = sorted(glob.glob(pattern), key=lambda p: (os.path.getmtime(p), p))
    return found[-1] if found else None


MANE_FILE = (_newest(os.path.join(RES, "hg38", "MANE.GRCh38*summary*.txt*"))
             or os.path.join(RES, "hg38", "MANE.GRCh38.summary.txt.gz"))

# ---- Tools -------------------------------------------------------------------------
TRIMMOMATIC = os.path.join(BIN, "trimmomatic")
TRIMMOMATIC_JAR = _newest(os.path.join(ENV_MAIN, "share", "trimmomatic*", "trimmomatic*.jar"))
TRIMMOMATIC_ADAPTERS = _newest(os.path.join(ENV_MAIN, "share", "trimmomatic*", "adapters", "TruSeq3-PE.fa"))

ANNOVAR_DIR = os.path.join(RES, "annovar")
ANNOVAR_CONVERT = os.path.join(ANNOVAR_DIR, "convert2annovar.pl")
ANNOVAR_TABLE = os.path.join(ANNOVAR_DIR, "table_annovar.pl")
ANNOVAR_DB = os.path.join(RES, "humandb")

MULTIQC = os.path.join(ENV_MULTIQC, "bin", "multiqc")
BWA = os.path.join(BIN, "bwa")
SAMTOOLS = os.path.join(BIN, "samtools")
GATK = os.path.join(BIN, "gatk")
BCFTOOLS = os.path.join(BIN, "bcftools")
FASTQC = os.path.join(BIN, "fastqc")
MAPINSIGHTS = os.path.join(RES, "mapinsights", "mapinsights")
R_BIN = os.path.join(ENV_R, "bin")


def _threads():
    try:
        t = int(os.environ.get("THREADS", ""))
    except ValueError:
        t = min(8, os.cpu_count() or 2)
    return max(2, t)


THREADS = _threads()
JAVA_MAX_HEAP = os.environ.get("JAVA_MAX_HEAP", "16g")
STAGE_TIMEOUT_SECONDS = 21600

CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://127.0.0.1:6380/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6380/0")

ALLOWED_EXTENSIONS = {"fastq", "fastq.gz", "fq", "fq.gz", "bed", "vcf", "vcf.gz"}

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "5000"))
SECRET_KEY = os.environ.get("SECRET_KEY", "")

# Unused placeholders
SMTP_HOST = ""
SMTP_PORT = 587
SMTP_USER = ""
SMTP_PASSWORD = ""
SMTP_FROM = ""
