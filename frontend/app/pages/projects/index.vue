<script setup lang="ts">
interface ProjectSummary {
  id: number
  name: string
  analysis_mode: string
  status: string
  progress_pct: number
  current_stage?: string | null
  created_at: string
}

const projects = ref<ProjectSummary[]>([])
const loading = ref(true)
const search = ref('')
const deletingId = ref<number | null>(null)

async function loadProjects() {
  loading.value = true
  try {
    projects.value = await apiFetch<ProjectSummary[]>('/projects')
  } finally {
    loading.value = false
  }
}

onMounted(loadProjects)

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return projects.value
  return projects.value.filter(
    (p) =>
      p.name.toLowerCase().includes(q) ||
      p.analysis_mode.toLowerCase().includes(q) ||
      p.status.toLowerCase().includes(q),
  )
})

async function deleteProject(id: number) {
  deletingId.value = id
  try {
    await apiFetch(`/projects/${id}`, { method: 'DELETE' })
    projects.value = projects.value.filter((p) => p.id !== id)
  } finally {
    deletingId.value = null
  }
}

function badgeColor(st: string): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  if (st === 'running') return 'info'
  if (st === 'finished') return 'success'
  if (st === 'error') return 'error'
  if (st === 'queued' || st === 'stopping') return 'warning'
  return 'neutral'
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Existing Analyses
        </h1>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Monitor live runs, resume interrupted pipelines, and inspect unlocked genomic files &amp; reports.
        </p>
      </div>
      <div class="flex items-center gap-2">
        <UInput v-model="search" placeholder="Filter by name, mode, status..." icon="i-lucide-search" class="w-64" />
        <UButton to="/" color="primary" size="sm" icon="i-lucide-circle-plus">
          New Analysis
        </UButton>
      </div>
    </div>

    <UCard>
      <div v-if="loading" class="py-12 text-center text-sm text-slate-500">Loading analyses...</div>
      <div v-else-if="!filtered.length" class="py-12 text-center space-y-3">
        <div class="text-sm text-slate-500">No analyses found.</div>
        <UButton to="/" color="primary" size="sm" icon="i-lucide-circle-plus">Start your first analysis</UButton>
      </div>
      <div v-else class="divide-y divide-slate-100 dark:divide-slate-800">
        <div
          v-for="p in filtered"
          :key="p.id"
          class="flex flex-wrap items-center justify-between gap-4 py-3.5 px-2 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-900/60 transition"
        >
          <NuxtLink :to="`/projects/${p.id}`" class="flex-1 min-w-[240px]">
            <div class="flex items-center gap-2.5">
              <span class="font-semibold text-sm text-slate-900 dark:text-white">{{ p.name }}</span>
              <UBadge :color="badgeColor(p.status)" variant="subtle" size="xs">{{ p.status }}</UBadge>
            </div>
            <div class="text-xs font-mono text-slate-500 mt-0.5">
              #{{ p.id }} &middot; {{ p.analysis_mode }} &middot; {{ p.current_stage || 'created' }}
            </div>
          </NuxtLink>

          <div class="flex items-center gap-3">
            <div class="w-28">
              <div class="flex justify-between text-[11px] font-mono text-slate-500 mb-1">
                <span>Progress</span>
                <span>{{ p.progress_pct }}%</span>
              </div>
              <div class="h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  class="h-full rounded-full transition-all"
                  :class="p.status === 'error' ? 'bg-rose-500' : p.status === 'finished' ? 'bg-emerald-500' : 'bg-teal-500'"
                  :style="{ width: `${p.progress_pct}%` }"
                />
              </div>
            </div>
            <UButton :to="`/projects/${p.id}`" size="xs" color="primary" variant="soft">
              Open
            </UButton>
            <UButton
              size="xs"
              color="error"
              variant="ghost"
              icon="i-lucide-trash"
              :loading="deletingId === p.id"
              :disabled="p.status === 'running' || p.status === 'queued'"
              @click="deleteProject(p.id)"
            />
          </div>
        </div>
      </div>
    </UCard>
  </div>
</template>
