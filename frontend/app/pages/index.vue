<script setup lang="ts">
import type { DagEdge, DagNode } from '~/components/WorkflowLinkerGraph.vue'

interface ProjectSummary {
  id: number
  name: string
  analysis_mode: string
  status: string
  progress_pct: number
  created_at: string
}

interface VerifyResponse {
  ok: boolean
  errors: string[]
  rows: Array<{
    row: number
    patient_id: string
    sample_name: string
    sample_type: string
    fastq_path: string
    filename: string
    size_mb: number
    ok: boolean
    message: string
  }>
  bed: { ok: boolean; message: string; regions: number }
  counts: { fastqs: number; samples: number; patients: number }
  dag: { nodes: DagNode[]; edges: DagEdge[] }
}

const router = useRouter()
const projectName = ref('')
const analysisMode = ref<'somatic_paired' | 'somatic_tumoronly' | 'germline'>('somatic_paired')
const retentionPolicy = ref<'keep_all' | 'keep_final_and_bams' | 'final_only'>('keep_final_and_bams')

const sheetFile = ref<File | null>(null)
const bedFile = ref<File | null>(null)
const activeProjectId = ref<number | null>(null)
const verifying = ref(false)
const starting = ref(false)
const actionError = ref('')
const verifyResult = ref<VerifyResponse | null>(null)

const recentProjects = ref<ProjectSummary[]>([])

const modeOptions = [
  {
    value: 'somatic_paired',
    label: 'Somatic Paired (Tumor + Normal)',
    description: 'Mutect2 paired calling with matched normal per patient_id',
  },
  {
    value: 'somatic_tumoronly',
    label: 'Somatic Tumor-Only',
    description: 'Mutect2 tumor-only calling with gnomAD germline resource',
  },
  {
    value: 'germline',
    label: 'Germline (HaplotypeCaller)',
    description: 'GATK4 HaplotypeCaller + VariantFiltration + ANNOVAR',
  },
]

const retentionOptions = [
  {
    value: 'keep_final_and_bams',
    label: 'Keep final outputs + BAMs (Recommended)',
    description: 'Drops trimmed FASTQs & raw VCFs; keeps BAM viewer, rare CSVs, MultiQC, MapInsights & PDFs.',
  },
  {
    value: 'keep_all',
    label: 'Keep all intermediate files',
    description: 'Retains trimmed FASTQs, BAMs, unfiltered/filtered VCFs, ANNOVAR intermediates & reports.',
  },
  {
    value: 'final_only',
    label: 'Final outputs only (minimal disk)',
    description: 'Deletes trimmed FASTQs, BAMs & raw VCFs after completion; keeps PDFs, rare CSVs, MultiQC & MapInsights.',
  },
]

const templateUrl = computed(() => `${useApiBase()}/templates/samplesheet?mode=${analysisMode.value}`)

async function loadProjects() {
  try {
    recentProjects.value = await apiFetch<ProjectSummary[]>('/projects')
  } catch {
    recentProjects.value = []
  }
}

onMounted(loadProjects)

function onSheetPicked(ev: Event) {
  const f = (ev.target as HTMLInputElement).files?.[0] || null
  sheetFile.value = f
  verifyResult.value = null
}

function onBedPicked(ev: Event) {
  const f = (ev.target as HTMLInputElement).files?.[0] || null
  bedFile.value = f
  verifyResult.value = null
}

async function verifyInputs() {
  actionError.value = ''
  if (!sheetFile.value) {
    actionError.value = 'Please select a sample sheet (TSV or CSV).'
    return
  }
  verifying.value = true
  try {
    if (!activeProjectId.value) {
      const name = projectName.value.trim() || `run_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, '_')}`
      const created = await apiFetch<ProjectSummary>('/projects', {
        method: 'POST',
        body: JSON.stringify({ name, analysis_mode: analysisMode.value }),
      })
      activeProjectId.value = created.id
    }
    const fd = new FormData()
    fd.append('analysis_mode', analysisMode.value)
    fd.append('samplesheet', sheetFile.value)
    if (bedFile.value) fd.append('bed_file', bedFile.value)

    verifyResult.value = await apiFetch<VerifyResponse>(`/projects/${activeProjectId.value}/verify`, {
      method: 'POST',
      body: fd,
    })
    await loadProjects()
  } catch (e: any) {
    actionError.value = e?.message || 'Verification failed'
  } finally {
    verifying.value = false
  }
}

async function startWorkflow() {
  if (!activeProjectId.value || !verifyResult.value?.ok) return
  starting.value = true
  actionError.value = ''
  try {
    await apiFetch(`/projects/${activeProjectId.value}/start`, {
      method: 'POST',
      body: JSON.stringify({ mode: 'fresh', retention_policy: retentionPolicy.value }),
    })
    await router.push(`/projects/${activeProjectId.value}`)
  } catch (e: any) {
    actionError.value = e?.message || 'Could not launch workflow'
  } finally {
    starting.value = false
  }
}

function badgeColor(st: string): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  if (st === 'running') return 'info'
  if (st === 'finished') return 'success'
  if (st === 'error') return 'error'
  if (st === 'queued') return 'warning'
  return 'neutral'
}
</script>

<template>
  <div class="space-y-8">
    <!-- Hero Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Launch Targeted Sequencing Analysis
        </h1>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Select your workflow, verify host FASTQ paths from your sample sheet, preview the parallel pipeline graph, and run locally.
        </p>
      </div>
      <UButton :to="templateUrl" external target="_blank" variant="outline" color="primary" size="sm" icon="i-lucide-file-spreadsheet">
        Download Sample Sheet Template
      </UButton>
    </div>

    <UAlert v-if="actionError" color="error" variant="subtle" :title="actionError" />

    <!-- Step 1: Workflow & Inputs -->
    <UCard>
      <template #header>
        <div class="flex items-center gap-2.5">
          <UBadge color="primary" size="sm">1</UBadge>
          <span class="font-semibold">Workflow &amp; Input Files</span>
        </div>
      </template>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div class="space-y-4">
          <UFormField label="Run Name" hint="Optional">
            <UInput v-model="projectName" placeholder="e.g. oral_cohort_batch_01" class="w-full" />
          </UFormField>

          <UFormField label="Analysis Workflow">
            <URadioGroup v-model="analysisMode" :items="modeOptions" value-key="value" />
          </UFormField>
        </div>

        <div class="space-y-4">
          <UFormField
            label="Sample Sheet (TSV / CSV)"
            description="Columns: patient_id, sample_name, sample_type (tumor|normal), fastq_path"
          >
            <input
              type="file"
              accept=".tsv,.csv,.txt"
              class="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-teal-600 file:px-3.5 file:py-2 file:text-xs file:font-semibold file:text-white hover:file:bg-teal-700 rounded-lg border border-slate-300 dark:border-slate-700 p-1.5"
              @change="onSheetPicked"
            />
          </UFormField>

          <UFormField label="Target Regions BED File" hint="Optional (.bed)">
            <input
              type="file"
              accept=".bed"
              class="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-slate-700 file:px-3.5 file:py-2 file:text-xs file:font-semibold file:text-white hover:file:bg-slate-800 rounded-lg border border-slate-300 dark:border-slate-700 p-1.5"
              @change="onBedPicked"
            />
          </UFormField>

          <div class="pt-1">
            <UButton color="primary" :loading="verifying" icon="i-lucide-shield-check" @click="verifyInputs">
              Verify Host Paths &amp; Build DAG Preview
            </UButton>
          </div>
        </div>
      </div>
    </UCard>

    <!-- Step 2: Verification Diagnostics -->
    <UCard v-if="verifyResult">
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2.5">
            <UBadge :color="verifyResult.ok ? 'success' : 'error'" size="sm">2</UBadge>
            <span class="font-semibold">File Verification &amp; Pairing Check</span>
          </div>
          <div class="flex items-center gap-2 text-xs font-mono">
            <UBadge color="neutral" variant="subtle">{{ verifyResult.counts.fastqs }} FASTQs</UBadge>
            <UBadge color="neutral" variant="subtle">{{ verifyResult.counts.samples }} Samples</UBadge>
            <UBadge color="primary" variant="subtle">{{ verifyResult.counts.patients }} Patients</UBadge>
            <UBadge :color="verifyResult.bed.ok ? 'success' : 'error'" variant="subtle">
              {{ verifyResult.bed.message }}
            </UBadge>
          </div>
        </div>
      </template>

      <div v-if="verifyResult.errors.length" class="mb-4 space-y-2">
        <UAlert
          v-for="(err, idx) in verifyResult.errors"
          :key="idx"
          color="error"
          variant="subtle"
          :title="err"
        />
      </div>

      <div class="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
        <table class="w-full text-left text-xs">
          <thead class="bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
            <tr>
              <th class="px-3 py-2">Row</th>
              <th class="px-3 py-2">Patient</th>
              <th class="px-3 py-2">Sample</th>
              <th class="px-3 py-2">Type</th>
              <th class="px-3 py-2">Host FASTQ Path</th>
              <th class="px-3 py-2">Size</th>
              <th class="px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
            <tr v-for="r in verifyResult.rows" :key="r.row">
              <td class="px-3 py-2 text-slate-400">{{ r.row }}</td>
              <td class="px-3 py-2 font-semibold">{{ r.patient_id }}</td>
              <td class="px-3 py-2">{{ r.sample_name }}</td>
              <td class="px-3 py-2">
                <UBadge :color="r.sample_type === 'tumor' ? 'warning' : 'info'" variant="subtle" size="xs">
                  {{ r.sample_type || '?' }}
                </UBadge>
              </td>
              <td class="px-3 py-2 max-w-[340px] truncate">{{ r.fastq_path }}</td>
              <td class="px-3 py-2 whitespace-nowrap">{{ r.size_mb }} MB</td>
              <td class="px-3 py-2">
                <UBadge :color="r.ok ? 'success' : 'error'" variant="subtle" size="xs">
                  {{ r.message }}
                </UBadge>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>

    <!-- Step 3: Pre-launch Visual-Linker Flow Diagram & Retention Policy -->
    <div v-if="verifyResult?.ok" class="space-y-4">
      <div class="flex items-center gap-2.5">
        <UBadge color="primary" size="sm">3</UBadge>
        <h2 class="font-semibold text-base">Workflow Preview &amp; Intermediate Retention</h2>
      </div>

      <WorkflowLinkerGraph
        :nodes="verifyResult.dag.nodes"
        :edges="verifyResult.dag.edges"
        preview-mode
      />

      <UCard>
        <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div class="flex-1">
            <div class="text-sm font-semibold mb-2">Intermediate File Retention</div>
            <URadioGroup v-model="retentionPolicy" :items="retentionOptions" value-key="value" />
          </div>
          <div class="flex items-center gap-3">
            <UButton
              color="primary"
              size="lg"
              :loading="starting"
              icon="i-lucide-play"
              @click="startWorkflow"
            >
              Start Workflow
            </UButton>
          </div>
        </div>
      </UCard>
    </div>

    <!-- Recent Runs -->
    <UCard v-if="recentProjects.length">
      <template #header>
        <span class="font-semibold text-sm">Recent Local Runs</span>
      </template>
      <div class="divide-y divide-slate-100 dark:divide-slate-800">
        <NuxtLink
          v-for="p in recentProjects"
          :key="p.id"
          :to="`/projects/${p.id}`"
          class="flex items-center justify-between gap-4 py-3 hover:bg-slate-50 dark:hover:bg-slate-900/60 px-2 rounded-lg transition"
        >
          <div>
            <div class="font-medium text-sm text-slate-900 dark:text-white">{{ p.name }}</div>
            <div class="text-xs font-mono text-slate-500">{{ p.analysis_mode }} &middot; #{{ p.id }}</div>
          </div>
          <div class="flex items-center gap-3">
            <span class="text-xs font-mono text-slate-500">{{ p.progress_pct }}%</span>
            <UBadge :color="badgeColor(p.status)" variant="subtle" size="xs">{{ p.status }}</UBadge>
          </div>
        </NuxtLink>
      </div>
    </UCard>
  </div>
</template>
