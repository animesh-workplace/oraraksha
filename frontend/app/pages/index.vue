<script setup lang="ts">
import type { DagEdge, DagNode } from '~/components/WorkflowLinkerGraph.vue'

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

const modeOptions = [
  {
    value: 'somatic_paired' as const,
    label: 'Somatic Paired',
    badge: 'Tumor + Normal',
    icon: 'i-lucide-git-compare',
    description: 'Mutect2 paired somatic calling with matched normal per patient_id.',
  },
  {
    value: 'somatic_tumoronly' as const,
    label: 'Somatic Tumor-Only',
    badge: 'Single Sample',
    icon: 'i-lucide-microscope',
    description: 'Mutect2 tumor-only calling filtered against gnomAD germline resource.',
  },
  {
    value: 'germline' as const,
    label: 'Germline',
    badge: 'HaplotypeCaller',
    icon: 'i-lucide-dna',
    description: 'GATK4 HaplotypeCaller + VariantFiltration + ANNOVAR rare exonic calls.',
  },
]

const retentionOptions = [
  {
    value: 'keep_final_and_bams' as const,
    label: 'Final Outputs + BAMs',
    badge: 'Recommended',
    icon: 'i-lucide-layers',
    description: 'Drops trimmed FASTQs & raw VCFs; keeps BAM viewer, rare CSVs, MultiQC, MapInsights & PDFs.',
  },
  {
    value: 'keep_all' as const,
    label: 'Keep All Files',
    badge: 'Full Archive',
    icon: 'i-lucide-hard-drive',
    description: 'Retains trimmed FASTQs, BAMs, unfiltered/filtered VCFs, ANNOVAR intermediates & reports.',
  },
  {
    value: 'final_only' as const,
    label: 'Final Outputs Only',
    badge: 'Minimal Disk',
    icon: 'i-lucide-sparkles',
    description: 'Deletes trimmed FASTQs, BAMs & raw VCFs after completion; keeps PDFs, rare CSVs, MultiQC & MapInsights.',
  },
]

const templateUrl = computed(() => `${useApiBase()}/templates/samplesheet?mode=${analysisMode.value}`)

function onSheetChanged(f: File | null) {
  sheetFile.value = f
  verifyResult.value = null
}

function onBedChanged(f: File | null) {
  bedFile.value = f
  verifyResult.value = null
}

async function verifyInputs() {
  actionError.value = ''
  if (!sheetFile.value) {
    actionError.value = 'Please drop or select a sample sheet (TSV or CSV).'
    return
  }
  verifying.value = true
  try {
    if (!activeProjectId.value) {
      const name = projectName.value.trim() || `run_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, '_')}`
      const created = await apiFetch<{ id: number }>('/projects', {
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
</script>

<template>
  <div class="space-y-8">
    <!-- Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          New Sequencing Analysis
        </h1>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Choose a workflow, drop your host-path sample sheet &amp; BED file, verify inputs, and monitor live progress.
        </p>
      </div>
      <UButton :to="templateUrl" external target="_blank" variant="outline" color="primary" size="sm" icon="i-lucide-file-spreadsheet">
        Download Sample Sheet Template
      </UButton>
    </div>

    <UAlert v-if="actionError" color="error" variant="subtle" :title="actionError" />

    <!-- Step 1: Workflow Cards & FilePond Inputs -->
    <UCard>
      <template #header>
        <div class="flex items-center gap-2.5">
          <UBadge color="primary" size="sm">1</UBadge>
          <span class="font-semibold">Workflow &amp; Input Files</span>
        </div>
      </template>

      <div class="space-y-6">
        <UFormField label="Analysis Name" hint="Optional">
          <UInput v-model="projectName" placeholder="e.g. oral_cohort_batch_01" class="max-w-md" />
        </UFormField>

        <!-- Single-Select Workflow Cards -->
        <div>
          <div class="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2.5">Select Workflow</div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
            <button
              v-for="opt in modeOptions"
              :key="opt.value"
              type="button"
              class="text-left rounded-xl border p-4 transition cursor-pointer relative"
              :class="analysisMode === opt.value
                ? 'border-teal-500 ring-2 ring-teal-500/30 bg-teal-50/50 dark:bg-teal-950/30'
                : 'border-slate-200 dark:border-slate-800 hover:border-teal-400 bg-white dark:bg-slate-900'"
              @click="analysisMode = opt.value; verifyResult = null"
            >
              <div class="flex items-center justify-between gap-2 mb-2">
                <div class="inline-flex items-center gap-2">
                  <span
                    class="inline-flex h-8 w-8 items-center justify-center rounded-lg"
                    :class="analysisMode === opt.value ? 'bg-teal-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'"
                  >
                    <UIcon :name="opt.icon" class="h-4 w-4" />
                  </span>
                  <span class="font-semibold text-sm text-slate-900 dark:text-white">{{ opt.label }}</span>
                </div>
                <UIcon
                  v-if="analysisMode === opt.value"
                  name="i-lucide-circle-check"
                  class="h-4 w-4 text-teal-600 dark:text-teal-400 shrink-0"
                />
              </div>
              <UBadge color="neutral" variant="subtle" size="xs" class="mb-2">{{ opt.badge }}</UBadge>
              <p class="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">{{ opt.description }}</p>
            </button>
          </div>
        </div>

        <!-- FilePond Dropzones -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-5">
          <div>
            <div class="text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">Sample Sheet (TSV / CSV)</div>
            <p class="text-xs text-slate-500 mb-2">Columns: <code class="font-mono">patient_id, sample_name, sample_type, fastq_path</code></p>
            <ClientOnly>
              <FilePondField
                accept=".tsv,.csv,.txt"
                label-idle='Drop sample sheet here or <span class="filepond--label-action">Browse</span>'
                @change="onSheetChanged"
              />
            </ClientOnly>
          </div>

          <div>
            <div class="text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">Target Regions BED <span class="text-xs text-slate-400 font-normal">(Optional)</span></div>
            <p class="text-xs text-slate-500 mb-2">Targeted capture intervals (<code class="font-mono">.bed</code>)</p>
            <ClientOnly>
              <FilePondField
                accept=".bed"
                label-idle='Drop target.bed here or <span class="filepond--label-action">Browse</span>'
                @change="onBedChanged"
              />
            </ClientOnly>
          </div>
        </div>

        <div class="flex justify-end">
          <UButton color="primary" size="md" :loading="verifying" icon="i-lucide-shield-check" @click="verifyInputs">
            Verify Host Paths &amp; Build Workflow Preview
          </UButton>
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

    <!-- Step 3: Pre-launch Flow Diagram & Single-Select Retention Cards -->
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
        <div class="space-y-5">
          <div>
            <div class="text-sm font-semibold mb-3">Intermediate File Retention</div>
            <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
              <button
                v-for="opt in retentionOptions"
                :key="opt.value"
                type="button"
                class="text-left rounded-xl border p-4 transition cursor-pointer"
                :class="retentionPolicy === opt.value
                  ? 'border-teal-500 ring-2 ring-teal-500/30 bg-teal-50/50 dark:bg-teal-950/30'
                  : 'border-slate-200 dark:border-slate-800 hover:border-teal-400 bg-white dark:bg-slate-900'"
                @click="retentionPolicy = opt.value"
              >
                <div class="flex items-center justify-between gap-2 mb-1.5">
                  <div class="inline-flex items-center gap-2">
                    <UIcon :name="opt.icon" class="h-4 w-4 text-teal-600 dark:text-teal-400" />
                    <span class="font-semibold text-sm text-slate-900 dark:text-white">{{ opt.label }}</span>
                  </div>
                  <UIcon
                    v-if="retentionPolicy === opt.value"
                    name="i-lucide-circle-check"
                    class="h-4 w-4 text-teal-600 dark:text-teal-400 shrink-0"
                  />
                </div>
                <UBadge color="neutral" variant="subtle" size="xs" class="mb-2">{{ opt.badge }}</UBadge>
                <p class="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">{{ opt.description }}</p>
              </button>
            </div>
          </div>

          <div class="flex justify-end">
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
  </div>
</template>
