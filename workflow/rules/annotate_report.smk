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
    priority: 40
    input:
        vcf=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz"),
    output:
        ann_vcf=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_multianno.vcf"),
    threads: RULE_THREADS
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
        python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('annotation', '{wildcards.prefix}', 'annovar_annotate', 'running')"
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
        python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('annotation', '{wildcards.prefix}', 'annovar_annotate', 'completed')"
        """


rule filter_and_csv:
    priority: 30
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
        drop_syn_flag="--drop-synonymous" if ANALYSIS_MODE == "germline" else "",
    shell:
        """
        set -euo pipefail
        python -m oraraksha_workflow_core.vcf_to_csv \
            --vcf "{input.ann_vcf}" \
            --out-csv "{output.ann_csv}" \
            --prefix "{wildcards.prefix}" \
            --tumor-sample "{params.tsm}" \
            --normal-sample "{params.nsm}"
        python -m oraraksha_workflow_core.filter_variants \
            --input-csv "{output.ann_csv}" \
            --subset-csv "{output.subset_csv}" \
            --final-csv "{output.final_csv}" \
            {params.paired_flag} {params.drop_syn_flag}
        """


if ANALYSIS_MODE in ("somatic_paired", "somatic_tumoronly"):

    def _germline_query_sample(prefix):
        if ANALYSIS_MODE == "somatic_paired":
            return SAMPLESHEET_PAIRS[prefix]["normal_sample"]
        return prefix

    rule annovar_annotate_germline:
        priority: 40
        input:
            vcf=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.calling.vcf.gz"),
        output:
            ann_vcf=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated.hg38_multianno.vcf"),
        threads: RULE_THREADS
        params:
            a_in=os.path.join(PROJECT_DIR, "annovar", "{prefix}.germline.annovar_in.vcf"),
            out_prefix=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated"),
            table_pl=ANNOVAR_TABLE,
            humandb=ANNOVAR_DB,
            protocol=_ANN_PROTOCOL,
            op=_ANN_OP,
            build=_ANN_BUILD,
        shell:
            """
            set -euo pipefail
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('germline_annotation', '{wildcards.prefix}', 'annovar_annotate_germline', 'running')"
            mkdir -p "$(dirname "{output.ann_vcf}")"
            bcftools annotate -x INFO/AC,INFO/AF,INFO/AN -O v -o "{params.a_in}" "{input.vcf}"
            perl "{params.table_pl}" "{params.a_in}" "{params.humandb}" -buildver "{params.build}" \
                -out "{params.out_prefix}" -protocol "{params.protocol}" -operation "{params.op}" \
                -nastring . -vcfinput -polish -remove -thread {threads}
            rm -f "{params.a_in}"
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('germline_annotation', '{wildcards.prefix}', 'annovar_annotate_germline', 'completed')"
            """

    rule filter_and_csv_germline:
        priority: 30
        input:
            ann_vcf=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated.hg38_multianno.vcf"),
        output:
            ann_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated.csv"),
            subset_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated.hg38_subset.csv"),
            final_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_germline_annotated.hg38_exonic_splicing_rare.csv"),
        params:
            gsm=lambda wc: _germline_query_sample(wc.prefix),
        shell:
            """
            set -euo pipefail
            python -m oraraksha_workflow_core.vcf_to_csv \
                --vcf "{input.ann_vcf}" \
                --out-csv "{output.ann_csv}" \
                --prefix "{wildcards.prefix}" \
                --tumor-sample "{params.gsm}" \
                --normal-sample ""
            python -m oraraksha_workflow_core.filter_variants \
                --input-csv "{output.ann_csv}" \
                --subset-csv "{output.subset_csv}" \
                --final-csv "{output.final_csv}" \
                --drop-synonymous
            """


def _pdf_germline_input(wc):
    if ANALYSIS_MODE in ("somatic_paired", "somatic_tumoronly"):
        return os.path.join(PROJECT_DIR, "annovar", f"{wc.prefix}_germline_annotated.hg38_exonic_splicing_rare.csv")
    return []


rule patient_pdf:
    priority: 10
    input:
        final_csv=os.path.join(PROJECT_DIR, "annovar", "{prefix}_annotated.hg38_exonic_splicing_rare.csv"),
        germline_csv=_pdf_germline_input,
        tbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{_query_sample(wc.prefix)}.sorted.bam"),
        mi_done=lambda wc: os.path.join(PROJECT_DIR, "mapinsights", f"{_query_sample(wc.prefix)}_mapinsights_qc.done"),
    output:
        pdf=os.path.join(PROJECT_DIR, "reports", "{prefix}_report.pdf"),
    params:
        tsm=lambda wc: _query_sample(wc.prefix),
        nbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{_normal_sample(wc.prefix)}.sorted.bam") if _normal_sample(wc.prefix) else "",
        nlabel=lambda wc: _normal_label(wc.prefix),
        germline_flag=lambda wc: f"--germline-csv '{os.path.join(PROJECT_DIR, 'annovar', f'{wc.prefix}_germline_annotated.hg38_exonic_splicing_rare.csv')}'" if ANALYSIS_MODE in ("somatic_paired", "somatic_tumoronly") else "",
        mode=ANALYSIS_MODE,
        proj_name=PROJECT_NAME,
        bed=BED_FILE,
        patients=os.path.join(PROJECT_DIR, "patients.tsv"),
        mane=MANE_FILE,
        mi_root=os.path.join(PROJECT_DIR, "mapinsights"),
    shell:
        """
        set -euo pipefail
        python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('report', '{wildcards.prefix}', 'patient_pdf', 'running')"
        mkdir -p "$(dirname "{output.pdf}")"
        python -m oraraksha_workflow_core.report_pdf \
            --final-csv "{input.final_csv}" \
            {params.germline_flag} \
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
        python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('report', '{wildcards.prefix}', 'patient_pdf', 'completed')"
        """
