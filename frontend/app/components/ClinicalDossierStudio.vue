<script setup lang="ts">
const props = defineProps<{
  projectId: number
  outputs: Record<string, string[]>
}>()

const apiBase = useApiBase()

const DRIVER_SET = new Set([
  'TP53', 'CASP8', 'FAT1', 'PIK3CA', 'NOTCH1', 'HRAS', 'KMT2B',
  'ARID2', 'EP300', 'FBXW7', 'BRCA2', 'TGFBR2', 'CDKN2A',
])

const ARTIFACT_TABS: Array<{ key: string; label: string }> = [
  { key: 'multiqc', label: 'MultiQC' },
  { key: 'qc', label: 'MapInsights QC' },
  { key: 'fastqc', label: 'FastQC' },
  { key: 'vcf_filtered', label: 'Filtered VCF' },
  { key: 'vcf_raw', label: 'Raw VCF' },
  { key: 'annovar', label: 'ANNOVAR' },
  { key: 'bams', label: 'BAM / BAI' },
]

const activeArtifactTab = ref('multiqc')
const selectedCsv = ref('')
const csvData = ref<{ filename: string; columns: string[]; rows: Record<string, string>[] } | null>(null)
const csvSearch = ref('')
const driversOnly = ref(false)
const reportPreviewUrl = ref<string | null>(null)
const reportPreviewTitle = ref('')

const pdfReports = computed(() => props.outputs.reports || [])
const rareCsvs = computed(() => props.outputs.annovar_filtered || [])

const filteredCsvRows = computed(() => {
  if (!csvData.value) return []
  const q = csvSearch.value.trim().toLowerCase()
  return csvData.value.rows.filter((r) => {
    const gene = (r['Gene.refGene'] || '').trim()
    if (driversOnly.value && !gene.split(/[;,]/).some((g) => DRIVER_SET.has(g.trim()))) return false
    if (!q) return true
    return Object.values(r).some((v) => String(v || '').toLowerCase().includes(q))
  })
})

function isDriverRow(row: Record<string, string>): boolean {
  const gene = (row['Gene.refGene'] || '').trim()
  return gene.split(/[;,]/).some((g) => DRIVER_SET.has(g.trim()))
}

async function loadCsv(relPath: string) {
  if (!relPath) return
  selectedCsv.value = relPath
  csvData.value = await apiFetch(`/projects/${props.projectId}/csv/${encodeURI(relPath)}`)
}

function previewInline(relPath: string) {
  reportPreviewTitle.value = relPath
  reportPreviewUrl.value = `${apiBase}/projects/${props.projectId}/files/${encodeURI(relPath)}?inline=1`
}

watch(
  rareCsvs,
  (list) => {
    if (list.length && !selectedCsv.value) {
      void loadCsv(list[0]!)
    }
  },
  { immediate: true },
)
</script>

<template>
  <div>
    <!-- Patient PDF Dossiers -->
    <div class="panel" style="margin-bottom: 1.25rem;">
      <div class="section-kicker">Clinical Reports</div>
      <h2 style="margin: 0 0 0.85rem; font-size: 1.08rem;">Patient Variant Dossiers (PDF)</h2>

      <div v-if="!pdfReports.length" style="color: var(--ink-muted); font-size: 0.88rem;">
        Patient PDF reports will appear here once Stage 07 completes.
      </div>

      <div class="grid-3">
        <div v-for="rep in pdfReports" :key="rep" class="panel-well" style="display: flex; flex-direction: column; gap: 0.65rem;">
          <div style="display: flex; align-items: center; gap: 0.5rem;">
            <SolarIcon name="document-text-linear" :size="20" />
            <strong class="tabular" style="font-size: 0.86rem; word-break: break-all;">{{ rep.split('/').pop() }}</strong>
          </div>
          <div style="display: flex; gap: 0.45rem;">
            <button type="button" class="btn btn-outline btn-sm" @click="previewInline(rep)">
              <SolarIcon name="eye-linear" :size="14" />
              <span>Preview</span>
            </button>
            <a class="btn btn-primary btn-sm" :href="`${apiBase}/projects/${projectId}/files/${encodeURI(rep)}`">
              <SolarIcon name="download-minimalistic-linear" :size="14" />
              <span>Download</span>
            </a>
          </div>
        </div>
      </div>
    </div>

    <!-- Inline Report Viewer -->
    <div v-if="reportPreviewUrl" class="panel" style="margin-bottom: 1.25rem; border-color: var(--teal);">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <strong class="tabular" style="font-size: 0.88rem;">{{ reportPreviewTitle }}</strong>
        <button type="button" class="btn btn-outline btn-sm" @click="reportPreviewUrl = null">Close Preview</button>
      </div>
      <iframe
        :src="reportPreviewUrl"
        title="Clinical report preview"
        style="width: 100%; height: 560px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: #fff;"
      />
    </div>

    <!-- Interactive Variant Explorer -->
    <div class="panel" style="margin-bottom: 1.25rem;">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.85rem;">
        <div>
          <div class="section-kicker">Variant Explorer</div>
          <h2 style="margin: 0; font-size: 1.05rem;">Rare Exonic &amp; Splicing Variants</h2>
        </div>

        <div v-if="rareCsvs.length" style="display: flex; gap: 0.5rem; flex-wrap: wrap; align-items: center;">
          <select v-model="selectedCsv" class="field-select" style="width: auto; padding: 0.34rem 0.6rem; font-size: 0.82rem;" @change="loadCsv(selectedCsv)">
            <option v-for="c in rareCsvs" :key="c" :value="c">{{ c.split('/').pop() }}</option>
          </select>
          <input
            v-model="csvSearch"
            class="field-input"
            style="width: 190px; padding: 0.34rem 0.6rem; font-size: 0.82rem;"
            placeholder="Filter gene, AA..."
          >
          <button
            type="button"
            class="btn btn-sm"
            :class="driversOnly ? 'btn-danger' : 'btn-outline'"
            @click="driversOnly = !driversOnly"
          >
            {{ driversOnly ? 'Drivers Only' : 'All Rare Variants' }}
          </button>
        </div>
      </div>

      <div v-if="!rareCsvs.length" style="color: var(--ink-muted); font-size: 0.88rem;">
        No filtered variant CSVs produced yet.
      </div>

      <div v-else-if="csvData" style="overflow: auto; max-height: 440px; border: 1px solid var(--border); border-radius: var(--radius-sm);">
        <table class="data-table">
          <thead>
            <tr>
              <th>Panel</th>
              <th v-for="col in csvData.columns" :key="col">{{ col }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(r, idx) in filteredCsvRows" :key="idx" :class="{ 'driver-row': isDriverRow(r) }">
              <td>
                <span v-if="isDriverRow(r)" class="pill pill-danger">DRIVER</span>
                <span v-else class="tabular" style="color: var(--ink-muted);">—</span>
              </td>
              <td v-for="col in csvData.columns" :key="col" class="tabular" style="font-size: 0.78rem;">{{ r[col] }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Secondary QC & Genomics Artifacts Drawer -->
    <div class="panel">
      <div class="section-kicker">Quality Control &amp; Genomic Artifacts</div>
      <div style="display: flex; gap: 0.4rem; flex-wrap: wrap; margin: 0.5rem 0 1rem;">
        <button
          v-for="tab in ARTIFACT_TABS"
          :key="tab.key"
          type="button"
          class="btn btn-sm"
          :class="activeArtifactTab === tab.key ? 'btn-primary' : 'btn-outline'"
          @click="activeArtifactTab = tab.key"
        >
          {{ tab.label }} ({{ (outputs[tab.key] || []).length }})
        </button>
      </div>

      <div v-if="!(outputs[activeArtifactTab] || []).length" style="color: var(--ink-muted); font-size: 0.86rem;">
        No files in this category yet.
      </div>
      <div
        v-for="f in outputs[activeArtifactTab] || []"
        :key="f"
        style="display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; padding: 0.45rem 0; border-bottom: 1px solid var(--border);"
      >
        <span class="tabular" style="font-size: 0.82rem; word-break: break-all;">{{ f }}</span>
        <div style="display: flex; gap: 0.35rem; flex-shrink: 0;">
          <button v-if="f.endsWith('.html') || f.endsWith('.pdf')" type="button" class="btn btn-outline btn-sm" @click="previewInline(f)">
            Preview
          </button>
          <a class="btn btn-primary btn-sm" :href="`${apiBase}/projects/${projectId}/files/${encodeURI(f)}`">
            <SolarIcon name="download-minimalistic-linear" :size="14" />
            <span>Download</span>
          </a>
        </div>
      </div>
    </div>
  </div>
</template>
