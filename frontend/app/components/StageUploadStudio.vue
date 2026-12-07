<script setup lang="ts">
const props = defineProps<{
  projectId: number
  analysisMode: string
  projectStatus: string
  files: Array<{ name: string; size_mb: number }>
  fastqIds: string[]
  samplesheet: { state: string; message: string }
  workerOnline: boolean
}>()

const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'launch'): void
}>()

const apiBase = useApiBase()
const isBusy = computed(() => ['queued', 'running', 'stopping'].includes(props.projectStatus))

const staging = ref<{
  fastq_pairs: Array<{ sample_id: string; r1: string; r2: string }>
  unpaired_fastqs: string[]
  samplesheet_pairs: Array<{ tumor_id: string; normal_id: string }>
  patient_rows: Array<{ sample_id: string; patient_name: string }>
}>({
  fastq_pairs: [],
  unpaired_fastqs: [],
  samplesheet_pairs: [],
  patient_rows: [],
})

const pairRows = ref<Array<{ col1: string; col2: string }>>([])
const patientRows = ref<Array<{ col1: string; col2: string }>>([])
const uploadError = ref('')
const sheetNotice = ref('')
const savingSheets = ref(false)

async function loadStagingSummary() {
  try {
    const s = await apiFetch<typeof staging.value>(`/projects/${props.projectId}/staging-summary`)
    staging.value = s
    pairRows.value = s.samplesheet_pairs.map((p) => ({ col1: p.tumor_id, col2: p.normal_id }))
    patientRows.value = s.patient_rows.map((p) => ({ col1: p.sample_id, col2: p.patient_name }))
  } catch {
    // ignore transient fetch errors
  }
}

function addPairRow() {
  const first = props.fastqIds[0] || ''
  const second = props.fastqIds[1] || ''
  pairRows.value.push({ col1: first, col2: second })
}

function addPatientRow() {
  const first = props.fastqIds[0] || ''
  patientRows.value.push({ col1: first, col2: '' })
}

async function savePairs() {
  savingSheets.value = true
  uploadError.value = ''
  sheetNotice.value = ''
  try {
    const res = await apiFetch<{ samplesheet_message: string }>(`/projects/${props.projectId}/uploads/sheets-json`, {
      method: 'POST',
      body: JSON.stringify({ kind: 'samplesheet', rows: pairRows.value }),
    })
    sheetNotice.value = res.samplesheet_message || 'Tumor-normal pairs saved.'
    emit('refresh')
    await loadStagingSummary()
  } catch (err) {
    uploadError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingSheets.value = false
  }
}

async function savePatients() {
  savingSheets.value = true
  uploadError.value = ''
  sheetNotice.value = ''
  try {
    await apiFetch(`/projects/${props.projectId}/uploads/sheets-json`, {
      method: 'POST',
      body: JSON.stringify({ kind: 'patients', rows: patientRows.value }),
    })
    sheetNotice.value = 'Patient names saved.'
    emit('refresh')
    await loadStagingSummary()
  } catch (err) {
    uploadError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingSheets.value = false
  }
}

async function removeFile(filename: string) {
  uploadError.value = ''
  try {
    await apiFetch(`/projects/${props.projectId}/uploads/staged/${encodeURIComponent(filename)}`, {
      method: 'DELETE',
    })
    emit('refresh')
    await loadStagingSummary()
  } catch (err) {
    uploadError.value = err instanceof Error ? err.message : String(err)
  }
}

function onFileUploaded() {
  uploadError.value = ''
  emit('refresh')
  void loadStagingSummary()
}

const readyToLaunch = computed(() => {
  if (isBusy.value) return false
  if (staging.value.fastq_pairs.length === 0) return false
  if (props.analysisMode === 'somatic_paired' && props.samplesheet.state !== 'ok') return false
  return true
})

onMounted(loadStagingSummary)
watch(() => props.files.length, loadStagingSummary)
watch(() => props.projectId, loadStagingSummary)
</script>

<template>
  <div>
    <!-- Preflight Readiness Bar -->
    <div class="panel-well preflight-bar" style="margin-bottom: 1.25rem;">
      <div class="preflight-checks">
        <span class="pill" :class="staging.fastq_pairs.length > 0 ? 'pill-success' : 'pill-warn'">
          <SolarIcon :name="staging.fastq_pairs.length > 0 ? 'check-circle-linear' : 'clock-circle-linear'" :size="14" />
          <span>{{ staging.fastq_pairs.length }} Paired Sample(s)</span>
        </span>
        <span
          v-if="analysisMode === 'somatic_paired'"
          class="pill"
          :class="samplesheet.state === 'ok' ? 'pill-success' : 'pill-warn'"
        >
          <SolarIcon :name="samplesheet.state === 'ok' ? 'check-circle-linear' : 'danger-triangle-linear'" :size="14" />
          <span>{{ samplesheet.state === 'ok' ? 'Pairing Verified' : 'Pairing Needed' }}</span>
        </span>
        <span class="pill" :class="workerOnline ? 'pill-teal' : 'pill-warn'">
          <SolarIcon name="cpu-bolt-linear" :size="14" />
          <span>{{ workerOnline ? 'Celery Worker Online' : 'Worker Offline' }}</span>
        </span>
      </div>
      <button type="button" class="btn btn-teal" :disabled="!readyToLaunch" @click="emit('launch')">
        <SolarIcon name="play-linear" :size="16" />
        <span>Launch Pipeline</span>
      </button>
    </div>

    <div v-if="uploadError" class="banner banner-danger" role="alert">
      <SolarIcon name="danger-triangle-linear" :size="18" />
      <span>{{ uploadError }}</span>
    </div>
    <div v-if="sheetNotice" class="banner banner-success" role="status">
      <SolarIcon name="check-circle-linear" :size="18" />
      <span>{{ sheetNotice }}</span>
    </div>

    <div class="grid-2" style="align-items: start;">
      <!-- Left: Unified FilePond Dropzone + File Manifest -->
      <div style="display: flex; flex-direction: column; gap: 1rem;">
        <div class="panel">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
            <div>
              <div class="section-kicker">Step A / Drop Sequencing Files</div>
              <h2 style="margin: 0; font-size: 1.05rem;">Unified FilePond Bench</h2>
            </div>
            <span class="pill">25 MB Chunks</span>
          </div>

          <FilePondUploader
            :project-id="projectId"
            :disabled="isBusy"
            @uploaded="onFileUploaded"
            @error="(m) => (uploadError = m)"
          />

          <div style="display: flex; gap: 0.9rem; flex-wrap: wrap; margin-top: 0.75rem; font-size: 0.78rem; color: var(--ink-muted);">
            <span>Accepted: <code class="tabular">.fastq.gz, .fq.gz, .bed, .tsv, .csv</code></span>
            <a :href="`${apiBase}/projects/demos/samplesheet.tsv`">Demo samplesheet.tsv</a>
            <a :href="`${apiBase}/projects/demos/patients.tsv`">Demo patients.tsv</a>
          </div>
        </div>

        <div class="panel">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
            <h3 style="margin: 0; font-size: 0.96rem;">Staged Files ({{ files.length }})</h3>
          </div>
          <div v-if="!files.length" style="color: var(--ink-muted); font-size: 0.86rem;">
            Drop FASTQ reads, optional target `.bed`, or TSV sheets above.
          </div>
          <div
            v-for="f in files"
            :key="f.name"
            style="display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; padding: 0.48rem 0; border-bottom: 1px solid var(--border);"
          >
            <span class="tabular" style="font-size: 0.82rem; word-break: break-all;">{{ f.name }}</span>
            <div style="display: flex; align-items: center; gap: 0.5rem; flex-shrink: 0;">
              <span class="tabular" style="font-size: 0.78rem; color: var(--ink-muted);">{{ f.size_mb }} MB</span>
              <button
                type="button"
                class="btn btn-outline btn-sm"
                :disabled="isBusy"
                title="Remove file"
                @click="removeFile(f.name)"
              >
                <SolarIcon name="trash-bin-minimalistic-linear" :size="14" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- Right: Auto-Paired Samples + Visual Pair & Patient Builder -->
      <div style="display: flex; flex-direction: column; gap: 1rem;">
        <div class="panel">
          <div class="section-kicker">Step B / Detected Read Pairs</div>
          <h2 style="margin: 0 0 0.75rem; font-size: 1.05rem;">Auto-Paired FASTQ Samples</h2>

          <div v-if="staging.unpaired_fastqs.length" class="banner banner-warn">
            <SolarIcon name="danger-triangle-linear" :size="18" />
            <span>Unpaired FASTQ(s): {{ staging.unpaired_fastqs.join(', ') }}. Paired-end R1 &amp; R2 files are required for alignment.</span>
          </div>

          <div v-if="!staging.fastq_pairs.length" style="color: var(--ink-muted); font-size: 0.86rem;">
            Upload paired-end reads (e.g. <code class="tabular">P1_T_R1.fastq.gz</code> + <code class="tabular">P1_T_R2.fastq.gz</code>) to detect samples automatically.
          </div>

          <div style="display: flex; flex-direction: column; gap: 0.55rem;">
            <div v-for="p in staging.fastq_pairs" :key="p.sample_id" class="panel-well" style="padding: 0.7rem 0.9rem;">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.25rem;">
                <strong class="tabular">{{ p.sample_id }}</strong>
                <span class="pill pill-success">R1 &amp; R2 Paired</span>
              </div>
              <div class="tabular" style="font-size: 0.75rem; color: var(--ink-muted);">
                {{ p.r1 }} &harr; {{ p.r2 }}
              </div>
            </div>
          </div>
        </div>

        <!-- Visual Tumor-Normal Pair Builder -->
        <div v-if="analysisMode === 'somatic_paired'" class="panel">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
            <div>
              <div class="section-kicker">Step C / Interactive Pairing</div>
              <h2 style="margin: 0; font-size: 1.05rem;">Tumor &amp; Matched Normal Pairs</h2>
            </div>
            <button type="button" class="btn btn-outline btn-sm" :disabled="isBusy" @click="addPairRow">+ Add Pair</button>
          </div>

          <p v-if="samplesheet.message" style="font-size: 0.82rem; color: var(--ink-muted); margin-top: 0;">
            {{ samplesheet.message }}
          </p>

          <div v-for="(row, idx) in pairRows" :key="idx" style="display: grid; grid-template-columns: 1fr 1fr auto; gap: 0.45rem; margin-bottom: 0.5rem;">
            <select v-if="fastqIds.length" v-model="row.col1" class="field-select" aria-label="Tumor sample ID">
              <option value="">Select Tumor ID</option>
              <option v-for="id in fastqIds" :key="id" :value="id">{{ id }}</option>
            </select>
            <input v-else v-model="row.col1" class="field-input" placeholder="Tumor ID">

            <select v-if="fastqIds.length" v-model="row.col2" class="field-select" aria-label="Normal sample ID">
              <option value="">Select Normal ID</option>
              <option v-for="id in fastqIds" :key="id" :value="id">{{ id }}</option>
            </select>
            <input v-else v-model="row.col2" class="field-input" placeholder="Normal ID">

            <button type="button" class="btn btn-outline btn-sm" @click="pairRows.splice(idx, 1)">
              <SolarIcon name="close-circle-linear" :size="15" />
            </button>
          </div>

          <button
            type="button"
            class="btn btn-primary btn-sm"
            :disabled="isBusy || savingSheets || !pairRows.length"
            @click="savePairs"
          >
            {{ savingSheets ? 'Saving...' : 'Save Tumor-Normal Pairing' }}
          </button>
        </div>

        <!-- Optional Patient Manifest Builder -->
        <div class="panel">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
            <div>
              <div class="section-kicker">Optional Metadata</div>
              <h2 style="margin: 0; font-size: 1.05rem;">Patient Report Names</h2>
            </div>
            <button type="button" class="btn btn-outline btn-sm" :disabled="isBusy" @click="addPatientRow">+ Add Patient</button>
          </div>

          <div v-for="(row, idx) in patientRows" :key="idx" style="display: grid; grid-template-columns: 1fr 1fr auto; gap: 0.45rem; margin-bottom: 0.5rem;">
            <select v-if="fastqIds.length" v-model="row.col1" class="field-select" aria-label="Sample ID">
              <option value="">Select Sample ID</option>
              <option v-for="id in fastqIds" :key="id" :value="id">{{ id }}</option>
            </select>
            <input v-else v-model="row.col1" class="field-input" placeholder="Sample ID">
            <input v-model="row.col2" class="field-input" placeholder="Patient Name">
            <button type="button" class="btn btn-outline btn-sm" @click="patientRows.splice(idx, 1)">
              <SolarIcon name="close-circle-linear" :size="15" />
            </button>
          </div>

          <button
            v-if="patientRows.length"
            type="button"
            class="btn btn-outline btn-sm"
            :disabled="isBusy || savingSheets"
            @click="savePatients"
          >
            Save Patient Names
          </button>
          <p v-else style="margin: 0; font-size: 0.82rem; color: var(--ink-muted);">
            Add patient labels for PDF headers, or drop a <code class="tabular">patients.tsv</code> into FilePond.
          </p>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.preflight-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.preflight-checks {
  display: flex;
  gap: 0.5rem;
  flex-wrap: wrap;
}
</style>
