"""Stage 4-5: BWA-MEM alignment, BAM indexing, and MapInsights post-alignment QC."""
import os


rule bwa_align:
    input:
        r1p=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R1_paired.fastq.gz"),
        r2p=os.path.join(PROJECT_DIR, "trimmed", "{sample}_R2_paired.fastq.gz"),
        ref=REF_GENOME,
    output:
        bam=os.path.join(PROJECT_DIR, "bams", "{sample}.sorted.bam"),
        bai=os.path.join(PROJECT_DIR, "bams", "{sample}.sorted.bam.bai"),
    threads: THREADS
    params:
        bwa_threads=lambda wc, threads: max(1, threads - 1) if threads > 1 else 1,
        sort_threads=lambda wc, threads: max(1, threads // 4) if threads > 1 else 1,
    shell:
        """
        set -euo pipefail
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('alignment', '{wildcards.sample}', 'bwa_align', 'running')"
        mkdir -p "$(dirname "{output.bam}")"
        bwa mem -t {params.bwa_threads} -R "@RG\\tID:{wildcards.sample}\\tSM:{wildcards.sample}\\tPL:ILLUMINA" \
            "{input.ref}" "{input.r1p}" "{input.r2p}" | \
            samtools sort -@ {params.sort_threads} -m 1G -l 4 --write-index -o "{output.bam}##idx##{output.bai}" -
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('alignment', '{wildcards.sample}', 'bwa_align', 'completed')"
        """


rule mapinsights_qc:
    input:
        bam=os.path.join(PROJECT_DIR, "bams", "{sample}.sorted.bam"),
        bai=os.path.join(PROJECT_DIR, "bams", "{sample}.sorted.bam.bai"),
    output:
        marker=os.path.join(PROJECT_DIR, "mapinsights", "{sample}_mapinsights_qc.done"),
    params:
        odir=os.path.join(PROJECT_DIR, "mapinsights", "{sample}"),
        zip_base=os.path.join(PROJECT_DIR, "mapinsights", "{sample}_mapinsights_qc"),
        bed_arg=f"-b '{BED_FILE}'" if BED_FILE else "",
        mi_bin=MAPINSIGHTS,
        ref=REF_GENOME,
    shell:
        """
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('qc', '{wildcards.sample}', 'mapinsights_qc', 'running')"
        mkdir -p "{params.odir}"
        if [ -x "{params.mi_bin}" ]; then
            if "{params.mi_bin}" bamqc -r "{params.ref}" {params.bed_arg} -o "{params.odir}/" -i "{input.bam}"; then
                python -c "import os, shutil, sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from report_pdf import embed_pngs_in_html; [embed_pngs_in_html(os.path.join(r, f)) for r, _, fs in os.walk('{params.odir}') for f in fs if f.lower().endswith('.html')]; shutil.make_archive('{params.zip_base}', 'zip', '{params.odir}')"
            else
                echo "WARNING: MapInsights failed for {wildcards.sample}; samtools fallback will be used in report" >&2
            fi
        else
            echo "WARNING: MapInsights binary missing at {params.mi_bin}; skipped" >&2
        fi
        touch "{output.marker}"
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('qc', '{wildcards.sample}', 'mapinsights_qc', 'completed')"
        """
