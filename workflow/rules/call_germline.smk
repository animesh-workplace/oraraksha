"""Stage 6b: Germline variant calling (GATK HaplotypeCaller — standalone & parallel)."""
import os

_GERMLINE_FILTER = config["filters"]["germline"]


def _parallel_germline_bam(wc):
    if ANALYSIS_MODE == "somatic_paired":
        return os.path.join(PROJECT_DIR, "bams", f"{SAMPLESHEET_PAIRS[wc.prefix]['normal_sample']}.sorted.bam")
    return os.path.join(PROJECT_DIR, "bams", f"{wc.prefix}.sorted.bam")


def _parallel_germline_bai(wc):
    return _parallel_germline_bam(wc) + ".bai"


if ANALYSIS_MODE == "germline":

    rule germline_calling:
        priority: 50
        input:
            bam=os.path.join(PROJECT_DIR, "bams", "{prefix}.sorted.bam"),
            bai=os.path.join(PROJECT_DIR, "bams", "{prefix}.sorted.bam.bai"),
            ref=REF_GENOME,
        output:
            raw=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.raw.vcf.gz"),
            flagged=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.flagged.vcf.gz"),
            passed=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.pass.vcf.gz"),
            manual=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz"),
            tbi=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz.tbi"),
        threads: RULE_THREADS
        params:
            heap=JAVA_MAX_HEAP,
            bed=BED_FLAG,
            expr=_GERMLINE_FILTER,
        shell:
            """
            set -euo pipefail
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'germline_calling', 'running')"
            mkdir -p "$(dirname "{output.manual}")"
            export JAVA_TOOL_OPTIONS="-Xmx{params.heap} -Djava.io.tmpdir=${{TMPDIR:-/app/data/.tmp}}"
            gatk HaplotypeCaller -R "{input.ref}" -I "{input.bam}" --native-pair-hmm-threads {threads} {params.bed} -O "{output.raw}"
            gatk VariantFiltration -R "{input.ref}" -V "{output.raw}" -O "{output.flagged}" \
                --filter-name FS60 --filter-expression "FS > 60.0" \
                --filter-name SOR3 --filter-expression "SOR > 3.0"
            bcftools view -f PASS -m2 -M2 -O z -o "{output.passed}" "{output.flagged}"
            bcftools filter -i "{params.expr}" -O z -o "{output.manual}" "{output.passed}"
            bcftools index -t "{output.manual}"
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'germline_calling', 'completed')"
            """


elif ANALYSIS_MODE in ("somatic_paired", "somatic_tumoronly"):

    rule germline_calling_parallel:
        priority: 50
        input:
            bam=_parallel_germline_bam,
            bai=_parallel_germline_bai,
            ref=REF_GENOME,
        output:
            raw=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.raw.vcf.gz"),
            flagged=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.flagged.vcf.gz"),
            passed=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.pass.vcf.gz"),
            manual=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.calling.vcf.gz"),
            tbi=os.path.join(PROJECT_DIR, "variants", "{prefix}.germline.calling.vcf.gz.tbi"),
        threads: RULE_THREADS
        params:
            heap=JAVA_MAX_HEAP,
            bed=BED_FLAG,
            expr=_GERMLINE_FILTER,
        shell:
            """
            set -euo pipefail
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('germline_calling', '{wildcards.prefix}', 'germline_calling_parallel', 'running')"
            mkdir -p "$(dirname "{output.manual}")"
            export JAVA_TOOL_OPTIONS="-Xmx{params.heap} -Djava.io.tmpdir=${{TMPDIR:-/app/data/.tmp}}"
            gatk HaplotypeCaller -R "{input.ref}" -I "{input.bam}" --native-pair-hmm-threads {threads} {params.bed} -O "{output.raw}"
            gatk VariantFiltration -R "{input.ref}" -V "{output.raw}" -O "{output.flagged}" \
                --filter-name FS60 --filter-expression "FS > 60.0" \
                --filter-name SOR3 --filter-expression "SOR > 3.0"
            bcftools view -f PASS -m2 -M2 -O z -o "{output.passed}" "{output.flagged}"
            bcftools filter -i "{params.expr}" -O z -o "{output.manual}" "{output.passed}"
            bcftools index -t "{output.manual}"
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('germline_calling', '{wildcards.prefix}', 'germline_calling_parallel', 'completed')"
            """
