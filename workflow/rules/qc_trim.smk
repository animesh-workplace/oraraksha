"""Stage 1-3: FastQC, MultiQC, and Trimmomatic."""
import os


rule fastqc:
    input:
        lambda wc: FASTQC_MAP[wc.fq_prefix],
    output:
        zip=os.path.join(PROJECT_DIR, "fastqc", "{fq_prefix}_fastqc.zip"),
        html=os.path.join(PROJECT_DIR, "fastqc", "{fq_prefix}_fastqc.html"),
    threads: THREADS
    params:
        outdir=os.path.join(PROJECT_DIR, "fastqc"),
        hook=os.path.join(SCRIPTS_DIR, "progress_hook.py"),
    shell:
        """
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('fastqc', '{wildcards.fq_prefix}', 'fastqc', 'running')"
        mkdir -p "{params.outdir}"
        fastqc -t {threads} --outdir "{params.outdir}" "{input}"
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('fastqc', '{wildcards.fq_prefix}', 'fastqc', 'completed')"
        """


rule multiqc:
    input:
        expand(os.path.join(PROJECT_DIR, "fastqc", "{fq_prefix}_fastqc.zip"), fq_prefix=sorted(FASTQC_MAP.keys())),
    output:
        os.path.join(PROJECT_DIR, "multiqc", "multiqc_report.html"),
    params:
        fastqc_dir=os.path.join(PROJECT_DIR, "fastqc"),
        outdir=os.path.join(PROJECT_DIR, "multiqc"),
    shell:
        """
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('multiqc', 'project', 'multiqc', 'running')"
        mkdir -p "{params.outdir}"
        multiqc "{params.fastqc_dir}" -o "{params.outdir}" --force
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('multiqc', 'project', 'multiqc', 'completed')"
        """


rule trim_pe:
    input:
        r1=lambda wc: PAIRED_SAMPLES[wc.sample][0],
        r2=lambda wc: PAIRED_SAMPLES[wc.sample][1],
    output:
        r1p=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R1_paired.fastq.gz"),
        r1u=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R1_unpaired.fastq.gz"),
        r2p=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R2_paired.fastq.gz"),
        r2u=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R2_unpaired.fastq.gz"),
    threads: THREADS
    params:
        heap=JAVA_MAX_HEAP,
    shell:
        """
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('trimming', '{wildcards.sample}', 'trim_pe', 'running')"
        mkdir -p "$(dirname "{output.r1p}")"
        TRIMMOMATIC_BIN="$(command -v trimmomatic)"
        ENV_PREFIX="$(dirname "$(dirname "$TRIMMOMATIC_BIN")")"
        ADAPTER="$(find "$ENV_PREFIX/share" -name "TruSeq3-PE.fa" 2>/dev/null | head -n 1 || true)"
        ILLUM=""
        if [ -n "$ADAPTER" ]; then ILLUM="ILLUMINACLIP:$ADAPTER:2:30:10"; fi
        trimmomatic -Xmx{params.heap} PE -threads {threads} -phred33 \
            "{input.r1}" "{input.r2}" \
            "{output.r1p}" "{output.r1u}" "{output.r2p}" "{output.r2u}" \
            $ILLUM SLIDINGWINDOW:4:20 MINLEN:36
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('trimming', '{wildcards.sample}', 'trim_pe', 'completed')"
        """
