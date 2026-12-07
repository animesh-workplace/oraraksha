#!/usr/bin/env bash
# OraRaksha installer. Installs everything inside this folder. No sudo needed.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
LOG="$HERE/install.log"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

trap 'echo; echo "ERROR: the installation stopped (line $LINENO)."; echo "Please send the file $LOG to the administrator."; echo "You can run ./install.sh again; it will continue where it stopped."' ERR

STEP=0
TOTAL=9
step() { STEP=$((STEP+1)); echo; echo "[$(date +%H:%M:%S)] Step $STEP/$TOTAL: $*"; }

echo "OraRaksha installer  ($(date))"
echo "Install folder: $HERE"

# ---------------------------------------------------------------- 1 checks
step "Checking this computer"
[ "$(uname -s)" = "Linux" ] || { echo "This portal needs Linux."; exit 1; }
[ "$(uname -m)" = "x86_64" ] || { echo "This portal needs a 64-bit x86_64 computer."; exit 1; }
MISSING=""
command -v bzip2 >/dev/null 2>&1 || MISSING="$MISSING bzip2"
if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then MISSING="$MISSING curl"; fi
if [ -n "$MISSING" ]; then
  echo "Missing programs:$MISSING"
  echo "Please run:  sudo apt install bzip2 curl"
  echo "then run ./install.sh again."
  exit 1
fi
FREE_KB="$(df -Pk "$HERE" | awk 'NR==2{print $4}')"
if [ "${FREE_KB:-0}" -lt $((12*1024*1024)) ]; then
  echo "Less than 12 GB of free disk space in this folder. Please free some space."
  exit 1
fi
echo "OK: Linux x86_64, enough disk space."

for f in resources/hg38/GRCh38.p14.genome.fa resources/hg38/GRCh38.p14.genome.fa.bwt \
         resources/hg38/af-only-gnomad.hg38.vcf.gz resources/annovar/table_annovar.pl; do
  [ -e "$HERE/$f" ] || echo "WARNING: reference file missing: $f (see resources/README.txt)"
done
[ -d "$HERE/resources/humandb" ] && [ -n "$(ls -A "$HERE/resources/humandb" 2>/dev/null)" ] \
  || echo "WARNING: resources/humandb is missing or empty (see resources/README.txt)"

# ---------------------------------------------------------------- 2 folders
step "Preparing folders"
mkdir -p env run data/projects data/db
[ -f resources/mapinsights/mapinsights ] && chmod +x resources/mapinsights/mapinsights || true
if [ ! -f data/.secret_key ]; then
  ( umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > data/.secret_key )
  chmod 600 data/.secret_key
  echo "Created data/.secret_key"
fi

# ---------------------------------------------------------------- 3 micromamba
step "Getting micromamba"
MM="$HERE/env/micromamba"
export MAMBA_ROOT_PREFIX="$HERE/env/mamba-root"
if [ ! -x "$MM" ]; then
  TMPD="$(mktemp -d "$HERE/env/mm.XXXXXX")"
  URL="https://micro.mamba.pm/api/micromamba/linux-64/latest"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$URL" -o "$TMPD/mm.tar.bz2"
  else
    wget -q -O "$TMPD/mm.tar.bz2" "$URL"
  fi
  tar -xjf "$TMPD/mm.tar.bz2" -C "$TMPD" bin/micromamba
  mv "$TMPD/bin/micromamba" "$MM"
  chmod +x "$MM"
  rm -rf "$TMPD"
fi
"$MM" --version

CH=(-c conda-forge -c bioconda --override-channels)
GATK_SPEC="${GATK_SPEC:-gatk4}"
INSTALL_R="${INSTALL_R:-1}"

# ---------------------------------------------------------------- 4 main env
step "Creating the main software environment (this is the longest step)"
if [ -x "$HERE/env/main/bin/python" ]; then
  echo "Environment 'main' already exists; skipping."
else
  "$MM" create -y -p "$HERE/env/main" "${CH[@]}" \
    python=3.11 flask flask-sqlalchemy flask-migrate celery redis-py redis-server \
    pandas reportlab gunicorn bwa samtools bcftools "$GATK_SPEC" \
    bioconda::fastqc trimmomatic perl
fi

# ---------------------------------------------------------------- 5 fastqc check
step "Checking FastQC"
fastqc_ok() { "$HERE/env/main/bin/fastqc" --version 2>/dev/null | head -1 | grep -q '^FastQC v'; }
fix_fastqc() {
  if ! fastqc_ok; then
    echo "FastQC is not the correct program. Reinstalling bioconda::fastqc ..."
    "$MM" install -y -p "$HERE/env/main" "${CH[@]}" --force-reinstall bioconda::fastqc
  fi
}
fix_fastqc
fastqc_ok || { echo "FastQC could not be installed correctly."; exit 1; }
"$HERE/env/main/bin/fastqc" --version

# ---------------------------------------------------------------- 6 multiqc
step "Creating the MultiQC environment"
if [ -x "$HERE/env/multiqc/bin/multiqc" ]; then
  echo "Environment 'multiqc' already exists; skipping."
else
  "$MM" create -y -p "$HERE/env/multiqc" "${CH[@]}" python=3.11 multiqc
fi

# ---------------------------------------------------------------- 7 R
step "Creating the R plotting environment"
if [ "$INSTALL_R" = "0" ]; then
  echo "INSTALL_R=0: skipping R environment (MapInsights plots may be limited)."
elif [ -x "$HERE/env/rplots/bin/Rscript" ]; then
  echo "Environment 'rplots' already exists; skipping."
else
  "$MM" create -y -p "$HERE/env/rplots" "${CH[@]}" r-base r-ggplot2 r-ggdendro r-gridextra
fi

# ---------------------------------------------------------------- 8 verify
step "Verifying the installation"
FAIL=0
for b in bwa samtools bcftools gatk fastqc trimmomatic celery gunicorn redis-server; do
  if [ -x "$HERE/env/main/bin/$b" ]; then echo "  ok  $b"; else echo "  MISSING  $b"; FAIL=1; fi
done
[ -x "$HERE/env/multiqc/bin/multiqc" ] && echo "  ok  multiqc" || { echo "  MISSING  multiqc"; FAIL=1; }
"$HERE/env/main/bin/python" -c "import flask, flask_sqlalchemy, flask_migrate, celery, redis, pandas, reportlab; print('  ok  python modules')" || FAIL=1
fix_fastqc
fastqc_ok && echo "  ok  fastqc (FastQC v...)" || FAIL=1
[ "$FAIL" = "0" ] || { echo "Verification failed."; exit 1; }

# ---------------------------------------------------------------- 9 finish
step "Finishing"
"$MM" clean --all -y >/dev/null 2>&1 || true
touch "$HERE/env/.installed"
echo
echo "Installation complete."
if [ "${START_AFTER:-1}" = "0" ]; then
  echo "Start the portal later with:  ./start.sh"
else
  exec "$HERE/start.sh"
fi
