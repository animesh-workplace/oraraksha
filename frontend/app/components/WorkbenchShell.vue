<script setup lang="ts">
interface ProjectSummaryItem {
  id: number
  name: string
  analysis_mode: string
  status: string
  current_stage: string | null
  progress_pct: number
}

const props = defineProps<{
  activeProjectId?: number | null
}>()

const emit = defineEmits<{
  (e: 'created', pid: number): void
}>()

const router = useRouter()
const projects = ref<ProjectSummaryItem[]>([])
const workerStatus = ref<{ mode: string; online: boolean; workers: string[] }>({
  mode: 'celery',
  online: false,
  workers: [],
})
const railFilter = ref('')
const showNewForm = ref(false)
const newName = ref('')
const newMode = ref<'somatic_paired' | 'somatic_tumoronly' | 'germline'>('somatic_paired')
const createError = ref('')

const modeCards: Array<{ value: 'somatic_paired' | 'somatic_tumoronly' | 'germline'; title: string; sub: string }> = [
  { value: 'somatic_paired', title: 'Somatic Paired', sub: 'Tumor + matched normal Mutect2' },
  { value: 'somatic_tumoronly', title: 'Tumor-Only', sub: 'Mutect2 + gnomAD hg38' },
  { value: 'germline', title: 'Germline', sub: 'GATK4 HaplotypeCaller' },
]

const filteredRail = computed(() => {
  const q = railFilter.value.trim().toLowerCase()
  if (!q) return projects.value
  return projects.value.filter((p) => p.name.toLowerCase().includes(q))
})

async function refreshSidebar() {
  try {
    const [list, ws] = await Promise.all([
      apiFetch<ProjectSummaryItem[]>('/projects'),
      apiFetch<typeof workerStatus.value>('/system/worker-status').catch(() => ({
        mode: 'celery',
        online: false,
        workers: [],
      })),
    ])
    projects.value = list
    workerStatus.value = ws
  } catch {
    // ignore if unauthenticated
  }
}

async function createRun() {
  createError.value = ''
  try {
    const created = await apiFetch<ProjectSummaryItem>('/projects', {
      method: 'POST',
      body: JSON.stringify({ name: newName.value.trim(), analysis_mode: newMode.value }),
    })
    newName.value = ''
    showNewForm.value = false
    await refreshSidebar()
    emit('created', created.id)
    await router.push(`/projects/${created.id}`)
  } catch (err) {
    createError.value = err instanceof Error ? err.message : String(err)
  }
}

defineExpose({ refreshSidebar, projects, workerStatus })

onMounted(refreshSidebar)
</script>

<template>
  <div class="workbench-shell">
    <aside class="workbench-rail panel" aria-label="Projects sidebar">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <span class="section-kicker" style="margin: 0;">Cohorts</span>
        <button type="button" class="btn btn-teal btn-sm" @click="showNewForm = !showNewForm">
          <SolarIcon name="add-folder-linear" :size="14" />
          <span>New Run</span>
        </button>
      </div>

      <div class="panel-well" style="padding: 0.6rem 0.75rem; margin-bottom: 0.75rem;">
        <div style="display: flex; align-items: center; justify-content: space-between; font-size: 0.78rem;">
          <span style="color: var(--ink-muted);">Compute Worker</span>
          <span class="pill" :class="workerStatus.online ? 'pill-success' : 'pill-warn'">
            {{ workerStatus.online ? 'Online' : 'Offline' }}
          </span>
        </div>
      </div>

      <input
        v-model="railFilter"
        class="field-input"
        style="padding: 0.42rem 0.65rem; font-size: 0.82rem; margin-bottom: 0.75rem;"
        placeholder="Filter cohorts..."
        aria-label="Filter cohorts"
      >

      <div class="rail-list">
        <NuxtLink
          v-for="p in filteredRail"
          :key="p.id"
          :to="`/projects/${p.id}`"
          class="rail-item"
          :class="{ active: activeProjectId === p.id }"
        >
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.4rem;">
            <strong style="font-size: 0.87rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ p.name }}</strong>
            <span
              class="status-dot"
              :class="p.status === 'finished' ? 'dot-ok' : p.status === 'error' ? 'dot-err' : ['running', 'queued', 'stopping'].includes(p.status) ? 'dot-busy' : 'dot-idle'"
            />
          </div>
          <div style="display: flex; justify-content: space-between; font-size: 0.73rem; color: var(--ink-muted); margin-top: 0.2rem;">
            <span class="tabular">{{ p.analysis_mode }}</span>
            <span class="tabular">{{ p.progress_pct }}%</span>
          </div>
        </NuxtLink>
        <div v-if="!filteredRail.length" style="font-size: 0.82rem; color: var(--ink-muted); text-align: center; padding: 1rem 0;">
          No cohorts yet.
        </div>
      </div>
    </aside>

    <section class="workbench-canvas">
      <div v-if="showNewForm" class="panel" style="margin-bottom: 1.25rem; border-color: var(--teal);">
        <div class="section-kicker">Initialize Sequencing Cohort</div>
        <h2 style="margin: 0 0 0.85rem; font-size: 1.15rem;">Create New Analysis Run</h2>
        <div v-if="createError" class="banner banner-danger">{{ createError }}</div>
        <form @submit.prevent="createRun">
          <div style="margin-bottom: 0.9rem;">
            <label class="field-label" for="wb-new-name">Project Name</label>
            <input id="wb-new-name" v-model="newName" class="field-input" placeholder="e.g. Oral Panel Batch 05" required maxlength="150">
          </div>
          <div class="grid-3" style="margin-bottom: 1rem;">
            <label
              v-for="m in modeCards"
              :key="m.value"
              class="panel mode-card"
              :class="{ selected: newMode === m.value }"
            >
              <input v-model="newMode" type="radio" name="wb_mode" :value="m.value" class="sr-only">
              <strong>{{ m.title }}</strong>
              <span style="font-size: 0.8rem; color: var(--ink-muted);">{{ m.sub }}</span>
            </label>
          </div>
          <div style="display: flex; gap: 0.5rem;">
            <button class="btn btn-teal btn-sm">Create &amp; Stage Files</button>
            <button type="button" class="btn btn-outline btn-sm" @click="showNewForm = false">Cancel</button>
          </div>
        </form>
      </div>

      <slot :worker-online="workerStatus.online" :projects="projects" :open-new="() => (showNewForm = true)" />
    </section>
  </div>
</template>

<style scoped>
.workbench-shell {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 1.25rem;
  align-items: start;
}

.workbench-rail {
  position: sticky;
  top: 76px;
  padding: 1rem;
}

.rail-list {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  max-height: 62vh;
  overflow: auto;
}

.rail-item {
  display: block;
  padding: 0.6rem 0.72rem;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  text-decoration: none;
  transition: border-color 0.14s ease, background 0.14s ease;
}
.rail-item:hover {
  background: var(--surface-well);
  text-decoration: none;
}
.rail-item.active {
  border-color: var(--teal);
  background: var(--teal-soft);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  flex-shrink: 0;
}
.dot-ok { background: var(--success); }
.dot-err { background: var(--danger); }
.dot-busy { background: #d97706; }
.dot-idle { background: var(--border-strong); }

.mode-card {
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  padding: 0.85rem;
}
.mode-card.selected {
  border-color: var(--teal);
  background: var(--teal-soft);
}

@media (max-width: 960px) {
  .workbench-shell {
    grid-template-columns: 1fr;
  }
  .workbench-rail {
    position: static;
  }
}
</style>
