"""Stage 7: ANNOVAR annotation, CSV conversion, rare exonic/splicing filtering, and PDF reports."""
import os

_ANN_PROTOCOL = config["annovar"]["protocol"]
_ANN_OP = config["annovar"]["operation"]
_ANN_BUILD = config["annovar"]["buildver"]


def _query_sample(prefix):
    if ANALYSIS_MODE == "somatic_paired":
        return SAMPLESHEET_PAIRS[prefix]["tumor_sample"]
    return prefix


def _normal_sample(prefix):
    if ANALYSIS_MODE == "somatic_paired":
        return SAMPLESHEET_PAIRS[prefix]["normal_sample"]
    return ""


def _normal_label(prefix):
    if ANALYSIS_MODE == "somatic_paired":
        return SAMPLESHEET_PAIRS[prefix]["normal_id"]
    return ""


rule annovar_annotate:
    input:
        vcf=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz"),
    output:
        ann_vcf=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_multianno.vcf"),
    threads: THREADS
    params:
        a_in=os.path.join(PROJECT_DIR, "annovar", "{prefix}.annovar_in.vcf"),
        out_prefix=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated"),
        table_pl=ANNOVAR_TABLE,
        humandb=ANNOVAR_DB,
        protocol=_ANN_PROTOCOL,
        op=_ANN_OP,
        build=_ANN_BUILD,
        mode=ANALYSIS_MODE,
    shell:
        """
        set -euo pipefail
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('annotation', '{wildcards.prefix}', 'annovar_annotate', 'running')"
        mkdir -p "$(dirname "{output.ann_vcf}")"
        if [ "{params.mode}" = "germline" ]; then
            bcftools annotate -x INFO/AC,INFO/AF,INFO/AN -O v -o "{params.a_in}" "{input.vcf}"
        else
            bcftools view -O v -o "{params.a_in}" "{input.vcf}"
        fi
        perl "{params.table_pl}" "{params.a_in}" "{params.humandb}" -buildver "{params.build}" \
            -out "{params.out_prefix}" -protocol "{params.protocol}" -operation "{params.op}" \
            -nastring . -vcfinput -polish -remove -thread {threads}
        rm -f "{params.a_in}"
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('annotation', '{wildcards.prefix}', 'annovar_annotate', 'completed')"
        """


rule filter_and_csv:
    input:
        ann_vcf=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_multianno.vcf"),
    output:
        ann_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.csv"),
        subset_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_subset.csv"),
        final_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_exonic_splicing_rare.csv"),
    params:
        tsm=lambda wc: _query_sample(wc.prefix),
        nsm=lambda wc: _normal_sample(wc.prefix),
        paired_flag="--paired" if ANALYSIS_MODE == "somatic_paired" else "",
    shell:
        """
        set -euo pipefail
        python "{SCRIPTS_DIR}/vcf_to_csv.py" \
            --vcf "{input.ann_vcf}" \
            --out-csv "{output.ann_csv}" \
            --prefix "{wildcards.prefix}" \
            --tumor-sample "{params.tsm}" \
            --normal-sample "{params.nsm}"
        python "{SCRIPTS_DIR}/filter_variants.py" \
            --input-csv "{output.ann_csv}" \
            --subset-csv "{output.subset_csv}" \
            --final-csv "{output.final_csv}" \
            {params.paired_flag}
        """


rule patient_pdf:
    input:
        final_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_exonic_splicing_rare.csv"),
        tbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{_query_sample(wc.prefix)}.sorted.bam"),
        mi_done=lambda wc: os.path.join(PROJECT_DIR, "mapinsights", f"{_query_sample(wc.prefix)}_mapinsights_qc.done"),
    output:
        pdf=os.path.join(PROJECT_DIR, "reports", "{prefix}_report.pdf"),
    params:
        tsm=lambda wc: _query_sample(wc.prefix),
        nbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{_normal_sample(wc.prefix)}.sorted.bam") if _normal_sample(wc.prefix) else "",
        nlabel=lambda wc: _normal_label(wc.prefix),
        mode=ANALYSIS_MODE,
        proj_name=PROJECT_NAME,
        bed=BED_FILE,
        patients=os.path.join(PROJECT_DIR, "patients.tsv"),
        mane=MANE_FILE,
        mi_root=os.path.join(PROJECT_DIR, "mapinsights"),
    shell:
        """
        set -euo pipefail
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('report', '{wildcards.prefix}', 'patient_pdf', 'running')"
        mkdir -p "$(dirname "{output.pdf}")"
        python "{SCRIPTS_DIR}/report_pdf.py" \
            --final-csv "{input.final_csv}" \
            --pdf-out "{output.pdf}" \
            --prefix "{wildcards.prefix}" \
            --query-sample "{params.tsm}" \
            --analysis-mode "{params.mode}" \
            --project-name "{params.proj_name}" \
            --tumor-bam "{input.tbam}" \
            --normal-bam "{params.nbam}" \
            --normal-label "{params.nlabel}" \
            --bed-file "{params.bed}" \
            --patients-tsv "{params.patients}" \
            --mane-file "{params.mane}" \
            --mi-root "{params.mi_root}"
        python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('annotation', '{wildcards.prefix}', 'patient_pdf', 'completed')"
        """
