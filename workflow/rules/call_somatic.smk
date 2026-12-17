"""Stage 6a: Somatic variant calling (Mutect2 paired + tumor-only)."""
import os

_SOMATIC_TO_FILTER = config["filters"]["somatic_tumoronly"]
_SOMATIC_PAIRED_FILTER = config["filters"]["somatic_paired"]


if ANALYSIS_MODE == "somatic_tumoronly":

    rule mutect2_tumoronly:
        priority: 50
        input:
            bam=os.path.join(PROJECT_DIR, "bams", "{prefix}.sorted.bam"),
            bai=os.path.join(PROJECT_DIR, "bams", "{prefix}.sorted.bam.bai"),
            ref=REF_GENOME,
            gnomad=GNOMAD_VCF,
        output:
            unfilt=os.path.join(PROJECT_DIR, "variants", "{prefix}.tumoronly.unfiltered.vcf.gz"),
            filt=os.path.join(PROJECT_DIR, "variants", "{prefix}.tumoronly.filtered.vcf.gz"),
            manual=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz"),
            tbi=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz.tbi"),
        threads: RULE_THREADS
        params:
            heap=JAVA_MAX_HEAP,
            bed=BED_FLAG,
            expr=_SOMATIC_TO_FILTER,
        shell:
            """
            set -euo pipefail
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'mutect2_tumoronly', 'running')"
            mkdir -p "$(dirname "{output.manual}")"
            export JAVA_TOOL_OPTIONS="-Xmx{params.heap} -Djava.io.tmpdir=${{TMPDIR:-/app/data/.tmp}}"
            gatk Mutect2 -R "{input.ref}" -I "{input.bam}" -tumor "{wildcards.prefix}" \
                --germline-resource "{input.gnomad}" --native-pair-hmm-threads {threads} \
                {params.bed} -O "{output.unfilt}"
            gatk FilterMutectCalls -R "{input.ref}" -V "{output.unfilt}" -O "{output.filt}"
            bcftools filter -i "{params.expr}" -O z -o "{output.manual}" "{output.filt}"
            bcftools index -t "{output.manual}"
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'mutect2_tumoronly', 'completed')"
            """


elif ANALYSIS_MODE == "somatic_paired":

    rule mutect2_paired:
        priority: 50
        input:
            tbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{SAMPLESHEET_PAIRS[wc.prefix]['tumor_sample']}.sorted.bam"),
            tbai=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{SAMPLESHEET_PAIRS[wc.prefix]['tumor_sample']}.sorted.bam.bai"),
            nbam=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{SAMPLESHEET_PAIRS[wc.prefix]['normal_sample']}.sorted.bam"),
            nbai=lambda wc: os.path.join(PROJECT_DIR, "bams", f"{SAMPLESHEET_PAIRS[wc.prefix]['normal_sample']}.sorted.bam.bai"),
            ref=REF_GENOME,
            gnomad=GNOMAD_VCF,
        output:
            unfilt=os.path.join(PROJECT_DIR, "variants", "{prefix}.paired.unfiltered.vcf.gz"),
            filt=os.path.join(PROJECT_DIR, "variants", "{prefix}.paired.filtered.vcf.gz"),
            manual=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz"),
            tbi=os.path.join(PROJECT_DIR, "variants", "{prefix}.calling.vcf.gz.tbi"),
        threads: RULE_THREADS
        params:
            heap=JAVA_MAX_HEAP,
            bed=BED_FLAG,
            tsm=lambda wc: SAMPLESHEET_PAIRS[wc.prefix]["tumor_sample"],
            nsm=lambda wc: SAMPLESHEET_PAIRS[wc.prefix]["normal_sample"],
            expr=_SOMATIC_PAIRED_FILTER,
        shell:
            """
            set -euo pipefail
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'mutect2_paired', 'running')"
            mkdir -p "$(dirname "{output.manual}")"
            export JAVA_TOOL_OPTIONS="-Xmx{params.heap} -Djava.io.tmpdir=${{TMPDIR:-/app/data/.tmp}}"
            gatk Mutect2 -R "{input.ref}" -I "{input.tbam}" -tumor "{params.tsm}" \
                -I "{input.nbam}" -normal "{params.nsm}" \
                --germline-resource "{input.gnomad}" --native-pair-hmm-threads {threads} \
                {params.bed} -O "{output.unfilt}"
            gatk FilterMutectCalls -R "{input.ref}" -V "{output.unfilt}" -O "{output.filt}"
            bcftools filter -i "{params.expr}" -O z -o "{output.manual}" "{output.filt}"
            bcftools index -t "{output.manual}"
            python -c "from oraraksha_workflow_core.progress_hook import emit_event; emit_event('calling', '{wildcards.prefix}', 'mutect2_paired', 'completed')"
            """
