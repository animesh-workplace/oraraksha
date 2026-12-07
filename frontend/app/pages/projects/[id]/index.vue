<script setup lang="ts">
const route = useRoute()
const router = useRouter()
const pid = Number(route.params.id)
const stream = useJobStream(pid)

type StudioTab = 'stage' | 'monitor' | 'dossier'
const activeTab = ref<StudioTab>('stage')
const shellRef = ref<{ refreshSidebar: () => Promise<void> } | null>(null)

const detail = ref<{
  project: {
    id: number
    name: string
    analysis_mode: string
    status: string
    current_stage: string | null
    progress_pct: number
    error_message: string | null
  }
  files: Array<{ name: string; size_mb: number }>
  fastq_ids: string[]
  samplesheet: { state: string; message: string }
  outputs: Record<string, string[]>
} | null>(null)

const logLines = ref<string[]>([])
const errorMsg = ref('')

function pickDefaultTab(status: string): StudioTab {
  const q = route.query.tab
  if (q === 'stage' || q === 'monitor' || q === 'dossier') return q
  if (status === 'finished') return 'dossier'
  if (['running', 'queued', 'stopping', 'error', 'stopped'].includes(status)) return 'monitor'
  return 'stage'
}

async function refresh(initial = false) {
  errorMsg.value = ''
  try {
    detail.value = await apiFetch(`/projects/${pid}`)
    if (initial && detail.value) {
      activeTab.value = pickDefaultTab(detail.value.project.status)
    }
    const lt = await apiFetch<{ lines: string[] }>(`/projects/${pid}/log-tail`).catch(() => ({ lines: [] }))
    logLines.value = lt.lines
    await shellRef.value?.refreshSidebar()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  }
}

function connectStream() {
  stream.start(async (update) => {
    if (!detail.value) return
    if (update.status) detail.value.project.status = update.status
    if (update.current_stage) detail.value.project.current_stage = update.current_stage
    if (typeof update.progress_pct === 'number') detail.value.project.progress_pct = update.progress_pct
    if (update.event?.state === 'finished') {
      await refresh(false)
      activeTab.value = 'dossier'
    } else if (update.event?.state === 'error' || update.event?.state === 'stopped') {
      await refresh(false)
    }
  })
}

async function startJob(mode: 'fresh' | 'resume') {
  errorMsg.value = ''
  try {
    await apiFetch(`/projects/${pid}/start`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    })
    activeTab.value = 'monitor'
    await refresh(false)
    connectStream()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  }
}

async function stopJob() {
  await apiFetch(`/projects/${pid}/stop`, { method: 'POST' })
  await refresh(false)
}

async function deleteCurrentProject() {
  if (!detail.value) return
  if (!confirm(`Delete project "${detail.value.project.name}" and all its files?`)) return
  await apiFetch(`/projects/${pid}`, { method: 'DELETE' })
  await router.push('/projects')
}

onMounted(async () => {
  await refresh(true)
  connectStream()
})
</script>

<template>
  <WorkbenchShell ref="shellRef" :active-project-id="pid">
    <template #default="{ workerOnline }">
      <div v-if="errorMsg" class="banner banner-danger" role="alert">
        <SolarIcon name="danger-triangle-linear" :size="18" />
        <span>{{ errorMsg }}</span>
      </div>

      <div v-if="detail">
        <!-- Studio Header -->
        <div class="panel" style="margin-bottom: 1rem;">
          <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap;">
            <div>
              <div class="section-kicker">Cohort Studio &middot; #{{ detail.project.id }}</div>
              <h1 class="split-heading" style="font-size: 2.15rem;">{{ detail.project.name }}</h1>
              <div style="display: flex; gap: 0.45rem; flex-wrap: wrap; margin-top: 0.45rem;">
                <span class="pill">{{ detail.project.analysis_mode }}</span>
                <span
                  class="pill"
                  :class="detail.project.status === 'finished' ? 'pill-success' : detail.project.status === 'error' ? 'pill-danger' : 'pill-warn'"
                >
                  {{ detail.project.status }} &middot; {{ detail.project.progress_pct }}%
                </span>
              </div>
            </div>

            <button
              type="button"
              class="btn btn-outline btn-sm"
              :disabled="['running', 'queued', 'stopping'].includes(detail.project.status)"
              @click="deleteCurrentProject"
            >
              <SolarIcon name="trash-bin-minimalistic-linear" :size="14" />
              <span>Delete Cohort</span>
            </button>
          </div>

          <!-- 3-Phase Guided Stepper Tabs -->
          <div class="studio-tabs" role="tablist" aria-label="Project workflow phases">
            <button
              type="button"
              role="tab"
              :aria-selected="activeTab === 'stage'"
              class="studio-tab"
              :class="{ active: activeTab === 'stage' }"
              @click="activeTab = 'stage'"
            >
              <span class="tabular tab-num">01</span>
              <span>Stage &amp; Pair</span>
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="activeTab === 'monitor'"
              class="studio-tab"
              :class="{ active: activeTab === 'monitor' }"
              @click="activeTab = 'monitor'"
            >
              <span class="tabular tab-num">02</span>
              <span>Monitor Run</span>
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="activeTab === 'dossier'"
              class="studio-tab"
              :class="{ active: activeTab === 'dossier' }"
              @click="activeTab = 'dossier'"
            >
              <span class="tabular tab-num">03</span>
              <span>Clinical Dossier</span>
            </button>
          </div>
        </div>

        <StageUploadStudio
          v-if="activeTab === 'stage'"
          :project-id="pid"
          :analysis-mode="detail.project.analysis_mode"
          :project-status="detail.project.status"
          :files="detail.files"
          :fastq-ids="detail.fastq_ids"
          :samplesheet="detail.samplesheet"
          :worker-online="workerOnline"
          @refresh="refresh(false)"
          @launch="startJob('fresh')"
        />

        <RunMonitorStudio
          v-else-if="activeTab === 'monitor'"
          :project-id="pid"
          :status="detail.project.status"
          :current-stage="detail.project.current_stage"
          :progress-pct="detail.project.progress_pct"
          :error-message="detail.project.error_message"
          :events="stream.events.value"
          :sse-connected="stream.connected.value"
          :log-lines="logLines"
          @start="startJob"
          @stop="stopJob"
          @refresh="refresh(false)"
        />

        <ClinicalDossierStudio
          v-else
          :project-id="pid"
          :outputs="detail.outputs"
        />
      </div>
    </template>
  </WorkbenchShell>
</template>

<style scoped>
.studio-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.5rem;
  margin-top: 1.15rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border);
}

.studio-tab {
  display: flex;
  align-items: center;
  gap: 0.55rem;
  padding: 0.65rem 0.85rem;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink-muted);
  font-weight: 600;
  font-size: 0.88rem;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease, color 0.15s ease;
}
.studio-tab:hover {
  background: var(--surface-well);
  color: var(--ink);
}
.studio-tab.active {
  border-color: var(--teal);
  background: var(--teal-soft);
  color: var(--teal-dark);
}
.tab-num {
  font-size: 0.74rem;
  padding: 0.12rem 0.42rem;
  border-radius: 999px;
  background: var(--surface);
  border: 1px solid var(--border);
}

@media (max-width: 720px) {
  .studio-tabs {
    grid-template-columns: 1fr;
  }
}
</style>
