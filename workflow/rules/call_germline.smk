"""Stage 6b: Germline variant calling (GATK HaplotypeCaller)."""
import os

_GERMLINE_FILTER = config["filters"]["germline"]


if ANALYSIS_MODE == "germline":

    rule germline_calling:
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
        threads: THREADS
        params:
            heap=JAVA_MAX_HEAP,
            bed=BED_FLAG,
            expr=_GERMLINE_FILTER,
        shell:
            """
            set -euo pipefail
            python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'germline_calling', 'running')"
            mkdir -p "$(dirname "{output.manual}")"
            export JAVA_TOOL_OPTIONS="-Xmx{params.heap}"
            gatk HaplotypeCaller -R "{input.ref}" -I "{input.bam}" --native-pair-hmm-threads {threads} {params.bed} -O "{output.raw}"
            gatk VariantFiltration -R "{input.ref}" -V "{output.raw}" -O "{output.flagged}" \
                --filter-name FS60 --filter-expression "FS > 60.0" \
                --filter-name SOR3 --filter-expression "SOR > 3.0"
            bcftools view -f PASS -m2 -M2 -O z -o "{output.passed}" "{output.flagged}"
            bcftools filter -i "{params.expr}" -O z -o "{output.manual}" "{output.passed}"
            bcftools index -t "{output.manual}"
            python -c "import sys; sys.path.insert(0, '{SCRIPTS_DIR}'); from progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'germline_calling', 'completed')"
            """
