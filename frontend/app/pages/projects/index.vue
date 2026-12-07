<script setup lang="ts">
const router = useRouter()
const shellRef = ref<{ projects: Array<{ id: number; name: string; analysis_mode: string; status: string; progress_pct: number }>; refreshSidebar: () => Promise<void> } | null>(null)

async function deleteProject(pid: number, pname: string) {
  if (!confirm(`Delete project "${pname}" and all its FASTQ, BAM, and PDF files?`)) return
  await apiFetch(`/projects/${pid}`, { method: 'DELETE' })
  await shellRef.value?.refreshSidebar()
}
</script>

<template>
  <WorkbenchShell ref="shellRef">
    <template #default="{ projects, openNew, workerOnline }">
      <div class="panel" style="margin-bottom: 1.25rem;">
        <div style="display: flex; justify-content: space-between; align-items: flex-end; gap: 1rem; flex-wrap: wrap;">
          <div>
            <div class="section-kicker">Sequencing Observatory Workbench</div>
            <h1 class="split-heading" style="font-size: 2.2rem;">Cohort Overview</h1>
            <p style="margin: 0.35rem 0 0; color: var(--ink-muted); font-size: 0.92rem;">
              Select a cohort from the rail or start a new run to stage FASTQ files with FilePond, configure pairs, and inspect clinical PDF dossiers.
            </p>
          </div>
          <button type="button" class="btn btn-teal" @click="openNew()">
            <SolarIcon name="add-folder-linear" :size="16" />
            <span>New Analysis Run</span>
          </button>
        </div>
      </div>

      <div class="grid-3" style="margin-bottom: 1.25rem;">
        <div class="panel">
          <div class="section-kicker">Total Cohorts</div>
          <div class="tabular" style="font-size: 1.7rem; font-weight: 600;">{{ projects.length }}</div>
        </div>
        <div class="panel">
          <div class="section-kicker">Completed Dossiers</div>
          <div class="tabular" style="font-size: 1.7rem; font-weight: 600; color: var(--success);">
            {{ projects.filter((p) => p.status === 'finished').length }}
          </div>
        </div>
        <div class="panel">
          <div class="section-kicker">Compute Engine</div>
          <div class="tabular" style="font-size: 1.15rem; font-weight: 600; margin-top: 0.35rem;" :style="{ color: workerOnline ? 'var(--teal)' : 'var(--warn)' }">
            {{ workerOnline ? 'Celery Online' : 'Celery Offline' }}
          </div>
        </div>
      </div>

      <div class="panel">
        <h2 style="margin: 0 0 0.85rem; font-size: 1.05rem;">Recent Cohorts</h2>
        <div style="overflow-x: auto;">
          <table class="data-table">
            <thead>
              <tr><th>Project</th><th>Mode</th><th>Status</th><th>Progress</th><th>Actions</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in projects" :key="p.id">
                <td>
                  <NuxtLink :to="`/projects/${p.id}`" style="font-weight: 600; color: var(--ink);">{{ p.name }}</NuxtLink>
                </td>
                <td><span class="pill">{{ p.analysis_mode }}</span></td>
                <td>
                  <span
                    class="pill"
                    :class="p.status === 'finished' ? 'pill-success' : p.status === 'error' ? 'pill-danger' : ['running', 'queued', 'stopping'].includes(p.status) ? 'pill-warn' : ''"
                  >
                    {{ p.status }}
                  </span>
                </td>
                <td style="min-width: 130px;">
                  <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <div class="progress-track" style="flex: 1;"><div class="progress-fill" :style="{ width: `${p.progress_pct}%` }" /></div>
                    <span class="tabular" style="font-size: 0.76rem;">{{ p.progress_pct }}%</span>
                  </div>
                </td>
                <td>
                  <div style="display: flex; gap: 0.45rem;">
                    <NuxtLink class="btn btn-primary btn-sm" :to="`/projects/${p.id}`">Open Studio</NuxtLink>
                    <button
                      type="button"
                      class="btn btn-danger btn-sm"
                      :disabled="['running', 'queued', 'stopping'].includes(p.status)"
                      @click="deleteProject(p.id, p.name)"
                    >
                      <SolarIcon name="trash-bin-minimalistic-linear" :size="14" />
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="!projects.length">
                <td colspan="5" style="text-align: center; color: var(--ink-muted); padding: 2rem;">
                  No cohorts yet. Click <strong>New Analysis Run</strong> to begin.
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </WorkbenchShell>
</template>
