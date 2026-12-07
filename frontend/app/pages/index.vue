<script setup lang="ts">
const { user } = useAuth()
const heroFlowcell = useAssetPath('/images/hero-flowcell.jpg')
const specimenReport = useAssetPath('/images/specimen-report.jpg')

const rootRef = ref<HTMLElement | null>(null)
const caps = ref<{ os: string; compute_mode: string; local_compute_available: boolean } | null>(null)

const activeMode = ref<'somatic_paired' | 'somatic_tumoronly' | 'germline'>('somatic_paired')
const activeStageIdx = ref(0)
const panelQuery = ref('')

const ANALYSIS_MODES = {
  somatic_paired: {
    label: 'Somatic Paired',
    subtitle: 'Tumor + matched normal subtraction',
    caller: 'GATK4 Mutect2 (paired) + FilterMutectCalls',
    panel: 'SOMATIC_PANEL (13 OSCC genes)',
    filter: 'Tumor DP >= 10, Normal DP >= 8, Tumor AD >= 3, Normal AD == 0, Tumor VAF >= 0.10, SB >= 1',
    note: 'Requires samplesheet.tsv mapping each tumor_id to its matched normal_id FASTQ pair.',
  },
  somatic_tumoronly: {
    label: 'Somatic Tumor-Only',
    subtitle: 'Unmatched tumor calling with gnomAD panel',
    caller: 'GATK4 Mutect2 + gnomAD hg38 germline resource',
    panel: 'SOMATIC_PANEL (13 OSCC genes)',
    filter: 'DP >= 10, AD >= 3, VAF >= 0.10, Forward/Reverse Strand Bias SB >= 1',
    note: 'Filters common population variants via 1000G < 1% and ranks exonic/splicing calls by VAF.',
  },
  germline: {
    label: 'Germline',
    subtitle: 'Constitutional variant discovery (v2)',
    caller: 'GATK4 HaplotypeCaller + VariantFiltration',
    panel: 'GERMLINE_PANEL (BRCA2 hereditary axis)',
    filter: 'FS <= 60.0, SOR <= 3.0, Biallelic PASS, DP >= 8, AD >= 3, VAF >= 0.20',
    note: 'Strips INFO/AC,AF,AN prior to ANNOVAR annotation and highlights germline susceptibility hits.',
  },
} as const

const STAGES = [
  { key: 'fastqc', num: '01', name: 'FastQC', rule: 'fastqc', desc: 'Per-FASTQ read base quality, GC distribution, and adapter screening in parallel.' },
  { key: 'multiqc', num: '02', name: 'MultiQC', rule: 'multiqc', desc: 'Aggregates per-sample FastQC metrics into a single interactive HTML dossier.' },
  { key: 'trimming', num: '03', name: 'Trimmomatic', rule: 'trim_pe', desc: 'TruSeq3-PE adapter clipping, SLIDINGWINDOW:4:20 quality trimming, and MINLEN:36.' },
  { key: 'alignment', num: '04', name: 'BWA-MEM & SAMtools', rule: 'bwa_align', desc: 'Streams GRCh38.p14 alignment with read-group tags straight into coordinate-sorted BAM + BAI.' },
  { key: 'qc', num: '05', name: 'MapInsights QC', rule: 'mapinsights_qc', desc: 'On-target depth and MAPQ profiling with automatic samtools coverage fallback.' },
  { key: 'calling', num: '06', name: 'GATK4 Variant Calling', rule: 'mutect2 / haplotype_caller', desc: 'Runs Mutect2 or HaplotypeCaller across target BED intervals followed by bcftools filtering.' },
  { key: 'annotation', num: '07', name: 'ANNOVAR + MANE + PDF', rule: 'annovar_annotate -> patient_pdf', desc: 'hg38 functional annotation, rare (<1%) VAF ranking, MANE Select priority, and clinical ReportLab PDF.' },
]

const DRIVER_GENES = [
  { gene: 'TP53', cls: 'Tumour Suppressor', pathway: 'G1/S Checkpoint & Apoptosis', impact: 'Loss of genome stability & apoptosis execution' },
  { gene: 'CASP8', cls: 'Tumour Suppressor', pathway: 'Extrinsic Apoptotic Cascade', impact: 'Evades death receptor-mediated cell death' },
  { gene: 'FAT1', cls: 'Tumour Suppressor', pathway: 'Wnt/beta-catenin & Hippo', impact: 'Enhances EMT, invasion, and stemness' },
  { gene: 'PIK3CA', cls: 'Oncogene', pathway: 'PI3K / AKT / mTOR Signaling', impact: 'Drives cell survival, growth, and metabolism' },
  { gene: 'NOTCH1', cls: 'Tumour Suppressor', pathway: 'Squamous Differentiation', impact: 'Blocks differentiation, retains stemness' },
  { gene: 'HRAS', cls: 'Oncogene', pathway: 'RAS / MAPK / ERK Signaling', impact: 'Sustained mitogenic growth (tobacco-linked)' },
  { gene: 'KMT2B', cls: 'Epigenetic Suppressor', pathway: 'H3K4 Histone Methylation', impact: 'Chromatin silencing of lineage markers' },
  { gene: 'ARID2', cls: 'Epigenetic Suppressor', pathway: 'SWI/SNF Remodeling', impact: 'Nucleosome & transcriptional dysregulation' },
  { gene: 'EP300', cls: 'Epigenetic Suppressor', pathway: 'HAT Coactivation', impact: 'Loss of p53 coactivation & control' },
  { gene: 'FBXW7', cls: 'Tumour Suppressor', pathway: 'Ubiquitin-Proteasome', impact: 'Accumulation of c-Myc & Cyclin E' },
  { gene: 'BRCA2', cls: 'Tumour Suppressor', pathway: 'HR DNA Repair (Somatic + Germline)', impact: 'Loss of DSB repair, genomic instability' },
  { gene: 'TGFBR2', cls: 'Tumour Suppressor', pathway: 'Canonical Smad Cytostatic Axis', impact: 'Loss of growth arrest & immune evasion' },
  { gene: 'CDKN2A', cls: 'Tumour Suppressor', pathway: 'CDK4/6-Rb Cell Cycle Axis', impact: 'Unrestricted G1 to S phase transition' },
]

const filteredGenes = computed(() => {
  const q = panelQuery.value.trim().toLowerCase()
  if (!q) return DRIVER_GENES
  return DRIVER_GENES.filter(
    (g) => g.gene.toLowerCase().includes(q) || g.pathway.toLowerCase().includes(q) || g.cls.toLowerCase().includes(q),
  )
})

onMounted(async () => {
  try {
    caps.value = await apiFetch('/system/capabilities')
  } catch {
    // ignore if backend offline during static check
  }
})

useRevealContext(rootRef, ({ gsap }) => {
  gsap.from('.hero-stagger .word-inner', {
    yPercent: 108,
    opacity: 0,
    duration: 0.72,
    stagger: 0.045,
    ease: 'power3.out',
    clearProps: 'transform,opacity',
  })
  gsap.from('.hero-fade', {
    y: 16,
    opacity: 0,
    duration: 0.65,
    stagger: 0.08,
    delay: 0.18,
    ease: 'power2.out',
    clearProps: 'transform,opacity',
  })

  gsap.utils.toArray<HTMLElement>('.scroll-section').forEach((sec) => {
    const words = sec.querySelectorAll('.word-inner')
    const blocks = sec.querySelectorAll('.reveal-block')
    const tl = gsap.timeline({
      scrollTrigger: {
        trigger: sec,
        start: 'top 80%',
        once: true,
      },
    })
    if (words.length) {
      tl.from(words, {
        yPercent: 105,
        opacity: 0,
        duration: 0.6,
        stagger: 0.035,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      })
    }
    if (blocks.length) {
      tl.from(
        blocks,
        {
          y: 18,
          opacity: 0,
          duration: 0.55,
          stagger: 0.07,
          ease: 'power2.out',
          clearProps: 'transform,opacity',
        },
        words.length ? '-=0.35' : 0,
      )
    }
  })
})
</script>

<template>
  <div ref="rootRef" class="landing-page">
    <!-- Section 1: Hero Viewport -->
    <section class="hero-grid" aria-labelledby="hero-title">
      <div class="hero-copy">
        <div class="eyebrow hero-fade">
          <SolarIcon name="dna-linear" :size="14" />
          <span>GRCh38.p14 &middot; Snakemake 8+ &middot; Pixi</span>
        </div>

        <SplitHeading
          id="hero-title"
          tag="h1"
          class="hero-stagger hero-display"
          text="Precision oral oncology sequencing, from raw FASTQ to signed clinical dossier."
          italic-part="clinical dossier"
        />

        <p class="hero-lead hero-fade">
          OraRaksha pairs reproducible Snakemake variant calling with a split Web-API and heavy-compute architecture, plus a cross-platform desktop observatory for Linux and Windows.
        </p>

        <div class="hero-actions hero-fade">
          <NuxtLink v-if="user" class="btn btn-primary" :to="user.role === 'admin' ? '/admin' : '/projects'">
            <span>Open Workspace</span>
            <SolarIcon name="arrow-right-linear" :size="16" />
          </NuxtLink>
          <template v-else>
            <NuxtLink class="btn btn-primary" to="/register">
              <span>Register Researcher</span>
              <SolarIcon name="arrow-right-linear" :size="16" />
            </NuxtLink>
            <NuxtLink class="btn btn-outline" to="/login">
              <SolarIcon name="lock-keyhole-linear" :size="16" />
              <span>Sign In</span>
            </NuxtLink>
          </template>
          <a class="btn btn-outline" href="#pipeline-specimen">
            <span>Inspect Pipeline</span>
          </a>
        </div>

        <div class="hero-telemetry hero-fade">
          <div class="tele-cell">
            <span class="tele-label">Panel Coverage</span>
            <strong class="tabular">13 Driver Genes</strong>
          </div>
          <div class="tele-cell">
            <span class="tele-label">Calling Modes</span>
            <strong class="tabular">Paired &middot; Tumor &middot; Germline</strong>
          </div>
          <div class="tele-cell">
            <span class="tele-label">Upload Protocol</span>
            <strong class="tabular">25 MB Resumable Chunks</strong>
          </div>
          <div v-if="caps" class="tele-cell">
            <span class="tele-label">Node Runtime</span>
            <strong class="tabular">{{ caps.os }} ({{ caps.local_compute_available ? 'Local' : 'Remote' }})</strong>
          </div>
        </div>
      </div>

      <div class="hero-visual hero-fade">
        <div class="editorial-frame hero-photo-frame">
          <img
            :src="heroFlowcell"
            alt="Beveled glass microfluidic DNA sequencing flowcell resting on dark anodized aluminum and warm alabaster laboratory stone"
            width="1200"
            height="900"
            loading="eager"
          >
        </div>
      </div>
    </section>

    <!-- Section 2: Analysis Modes -->
    <section class="landing-section scroll-section" aria-labelledby="modes-heading">
      <div class="section-header">
        <div class="section-kicker">01 / Calling Specifications</div>
        <SplitHeading
          id="modes-heading"
          tag="h2"
          class="section-display"
          text="Three validated calling modes, one unified pipeline."
          italic-part="unified pipeline"
        />
      </div>

      <div class="mode-tabs reveal-block" role="tablist" aria-label="Analysis modes">
        <button
          v-for="(m, key) in ANALYSIS_MODES"
          :key="key"
          type="button"
          role="tab"
          :aria-selected="activeMode === key"
          class="mode-tab"
          :class="{ active: activeMode === key }"
          @click="activeMode = key"
        >
          <strong>{{ m.label }}</strong>
          <span>{{ m.subtitle }}</span>
        </button>
      </div>

      <div class="panel reveal-block" role="tabpanel">
        <div class="grid-3">
          <div>
            <div class="spec-label">Variant Caller</div>
            <div class="spec-val">{{ ANALYSIS_MODES[activeMode].caller }}</div>
          </div>
          <div>
            <div class="spec-label">Clinical Gene Panel</div>
            <div class="spec-val">{{ ANALYSIS_MODES[activeMode].panel }}</div>
          </div>
          <div>
            <div class="spec-label">BCFTools Hard Filter</div>
            <div class="spec-val tabular" style="font-size: 0.82rem;">{{ ANALYSIS_MODES[activeMode].filter }}</div>
          </div>
        </div>
        <p style="margin: 1rem 0 0; color: var(--ink-muted); font-size: 0.9rem;">
          {{ ANALYSIS_MODES[activeMode].note }}
        </p>
      </div>
    </section>

    <!-- Section 3: 7-Stage Snakemake DAG & 13-Gene Panel Specimen -->
    <section id="pipeline-specimen" class="landing-section scroll-section" aria-labelledby="dag-heading">
      <div class="section-header">
        <div class="section-kicker">02 / Execution Graph &amp; Driver Panel</div>
        <SplitHeading
          id="dag-heading"
          tag="h2"
          class="section-display"
          text="Resumable Snakemake orchestration paired with MANE-prioritized annotation."
          italic-part="MANE-prioritized annotation"
        />
      </div>

      <div class="grid-2" style="align-items: start;">
        <div class="panel reveal-block">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.9rem;">
            <strong style="font-size: 0.95rem;">7-Stage Snakemake DAG</strong>
            <span class="pill pill-teal">Live SSE Events</span>
          </div>
          <div class="stage-list">
            <button
              v-for="(st, idx) in STAGES"
              :key="st.key"
              type="button"
              class="stage-row"
              :class="{ active: activeStageIdx === idx }"
              @click="activeStageIdx = idx"
            >
              <span class="tabular stage-num">{{ st.num }}</span>
              <span style="text-align: left; flex: 1;">
                <strong style="display: block; font-size: 0.9rem;">{{ st.name }}</strong>
                <code style="font-size: 0.74rem; color: var(--ink-muted);">{{ st.rule }}</code>
              </span>
              <SolarIcon name="arrow-right-linear" :size="15" />
            </button>
          </div>
          <div class="panel-well" style="margin-top: 0.9rem;">
            <div class="spec-label">Stage {{ STAGES[activeStageIdx]?.num }} Detail</div>
            <p style="margin: 0.25rem 0 0; font-size: 0.88rem;">{{ STAGES[activeStageIdx]?.desc }}</p>
          </div>
        </div>

        <div class="panel reveal-block">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; margin-bottom: 0.9rem; flex-wrap: wrap;">
            <strong style="font-size: 0.95rem;">Oral Cancer Driver Panel ({{ filteredGenes.length }}/13)</strong>
            <div style="position: relative; min-width: 200px;">
              <input
                v-model="panelQuery"
                class="field-input"
                style="padding: 0.36rem 0.65rem; font-size: 0.82rem;"
                placeholder="Filter gene or pathway..."
                aria-label="Filter driver genes"
              >
            </div>
          </div>
          <div style="max-height: 410px; overflow: auto; border: 1px solid var(--border); border-radius: var(--radius-sm);">
            <table class="data-table">
              <thead>
                <tr><th>Gene</th><th>Class</th><th>Pathway</th></tr>
              </thead>
              <tbody>
                <tr v-for="g in filteredGenes" :key="g.gene">
                  <td><strong class="tabular">{{ g.gene }}</strong></td>
                  <td><span class="pill">{{ g.cls }}</span></td>
                  <td style="font-size: 0.82rem; color: var(--ink-muted);">{{ g.pathway }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <!-- Section 4: Split Server & Desktop Architecture -->
    <section class="landing-section scroll-section" aria-labelledby="infra-heading">
      <div class="section-header">
        <div class="section-kicker">03 / Compute Topology</div>
        <SplitHeading
          id="infra-heading"
          tag="h2"
          class="section-display"
          text="Engineered for heavy Linux compute nodes and universal desktops."
          italic-part="universal desktops"
        />
      </div>

      <div class="grid-2" style="align-items: center;">
        <div class="editorial-frame reveal-block" style="aspect-ratio: 4 / 3;">
          <img
            :src="specimenReport"
            alt="Minimalist overhead studio photograph of optical glass microscope slides, matte anodized sample tray, and archival paper sheets"
            width="1200"
            height="900"
            loading="lazy"
          >
        </div>

        <div style="display: flex; flex-direction: column; gap: 0.9rem;" class="reveal-block">
          <div class="panel panel-hover">
            <div style="display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.35rem;">
              <SolarIcon name="server-2-linear" :size="18" />
              <strong>Server A — Web Edge &amp; API Gateway</strong>
            </div>
            <p style="margin: 0; font-size: 0.88rem; color: var(--ink-muted);">
              Runs Nuxt 4 (Bun), FastAPI, PostgreSQL, and Redis behind Anubis PoW and rootless Nginx. Streams 25 MB FASTQ chunks directly onto an <code class="tabular">sshfs</code>/<code class="tabular">rclone</code> mount from Server B.
            </p>
          </div>

          <div class="panel panel-hover">
            <div style="display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.35rem;">
              <SolarIcon name="cpu-bolt-linear" :size="18" />
              <strong>Server B — Heavy Bioinformatics Worker</strong>
            </div>
            <p style="margin: 0; font-size: 0.88rem; color: var(--ink-muted);">
              Runs Celery + Pixi + Snakemake directly on local NVMe storage (zero FUSE overhead for BWA &amp; GATK4), pushing live per-sample progress over an outbound SSH tunnel.
            </p>
          </div>

          <div class="panel panel-hover">
            <div style="display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.35rem;">
              <SolarIcon name="laptop-linear" :size="18" />
              <strong>Desktop — Linux &amp; Windows Universal App</strong>
            </div>
            <p style="margin: 0; font-size: 0.88rem; color: var(--ink-muted);">
              Tauri v2 bundles the Nuxt observatory and local FastAPI sidecar: native <code class="tabular">Pixi + Snakemake</code> on Linux, and zero-WSL2 remote compute + report viewing on Windows.
            </p>
          </div>
        </div>
      </div>
    </section>

    <!-- Section 5: Final CTA -->
    <section class="panel-dark landing-cta scroll-section" aria-labelledby="cta-heading">
      <div style="max-width: 680px;">
        <div class="section-kicker" style="color: #9bb5cf;">04 / Ready For Analysis</div>
        <SplitHeading
          id="cta-heading"
          tag="h2"
          class="section-display"
          style="color: #f6f5f0;"
          text="Start a somatic or germline sequencing project."
          italic-part="sequencing project"
        />
        <p style="color: #b7c5d3; margin: 0.75rem 0 1.25rem;">
          Upload paired-end FASTQ reads, validate your samplesheet client-side, and monitor every Snakemake rule in real time.
        </p>
        <div style="display: flex; gap: 0.75rem; flex-wrap: wrap;">
          <NuxtLink class="btn btn-teal" :to="user ? '/projects' : '/register'">
            <span>{{ user ? 'Go to Projects' : 'Create Researcher Account' }}</span>
            <SolarIcon name="arrow-right-linear" :size="16" />
          </NuxtLink>
          <NuxtLink class="btn btn-outline" to="/login?role=admin">
            <SolarIcon name="shield-user-linear" :size="16" />
            <span>Administrator Sign In</span>
          </NuxtLink>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr);
  gap: 2.5rem;
  align-items: center;
  min-height: calc(100vh - 140px);
  padding: 1rem 0 2.5rem;
  border-bottom: 1px solid var(--border);
}

.hero-display {
  font-size: clamp(2.4rem, 4.3vw, 3.85rem);
  margin-top: 1rem;
}

.hero-lead {
  font-size: 1.05rem;
  color: var(--ink-muted);
  max-width: 56ch;
  margin: 1.15rem 0 1.4rem;
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.7rem;
}

.hero-telemetry {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 0.75rem;
  margin-top: 1.75rem;
  padding-top: 1.25rem;
  border-top: 1px solid var(--border);
}

.tele-cell {
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
}
.tele-label {
  font-family: var(--font-mono);
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
}

.hero-photo-frame {
  aspect-ratio: 4 / 3;
}

.landing-section {
  padding: 4rem 0;
  border-bottom: 1px solid var(--border);
}

.section-header {
  max-width: 760px;
  margin-bottom: 1.8rem;
}

.section-display {
  font-size: clamp(1.9rem, 3vw, 2.75rem);
}

.mode-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.85rem;
  margin-bottom: 1rem;
}

.mode-tab {
  text-align: left;
  padding: 1rem 1.1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  color: var(--ink);
  transition: border-color 0.16s ease, background 0.16s ease, transform 0.14s ease;
}
.mode-tab span {
  font-size: 0.82rem;
  color: var(--ink-muted);
}
.mode-tab:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
}
.mode-tab.active {
  border-color: var(--teal);
  background: var(--teal-soft);
}

.spec-label {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
  margin-bottom: 0.25rem;
}
.spec-val {
  font-weight: 600;
  color: var(--ink);
}

.stage-list {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}

.stage-row {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.6rem 0.75rem;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink);
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease;
}
.stage-row:hover {
  background: var(--surface-well);
}
.stage-row.active {
  border-color: var(--teal);
  background: var(--teal-soft);
}
.stage-num {
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--teal-dark);
}

.landing-cta {
  margin-top: 3.5rem;
  padding: 2.5rem;
}

@media (max-width: 960px) {
  .hero-grid {
    grid-template-columns: 1fr;
    min-height: auto;
    padding-top: 0.5rem;
  }
  .mode-tabs {
    grid-template-columns: 1fr;
  }
}
</style>
