<script setup lang="ts">
useSeoMeta({
  title: 'Projects — OraRaksha',
  robots: 'noindex, nofollow',
})
interface ProjectSummary {
  id: number
  name: string
  analysis_mode: string
  status: string
  progress_pct: number
  current_stage?: string | null
  created_at: string
  started_at?: string | null
  finished_at?: string | null
}

const projects = ref<ProjectSummary[]>([])
const loading = ref(true)
const search = ref('')
const deletingId = ref<number | null>(null)
const page = ref(1)
const pageSize = ref(10)
const nowTick = ref(Date.now())
let tickTimer: ReturnType<typeof setInterval> | null = null

watch([search, pageSize], () => {
  page.value = 1
})

async function loadProjects() {
  loading.value = true
  try {
    projects.value = await apiFetch<ProjectSummary[]>('/projects', {
      query: { started_only: 'true' },
    })
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadProjects()
  tickTimer = setInterval(() => {
    if (projects.value.some((p) => p.status === 'running' || p.status === 'queued')) {
      nowTick.value = Date.now()
    }
  }, 1000)
})

onBeforeUnmount(() => {
  if (tickTimer) {
    clearInterval(tickTimer)
    tickTimer = null
  }
})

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

const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))

const currentPage = computed(() => Math.min(page.value, totalPages.value))

const paginated = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

const pageNumbers = computed(() => {
  const total = totalPages.value
  const cur = currentPage.value
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages = new Set<number>([1, total, cur - 1, cur, cur + 1].filter((n) => n >= 1 && n <= total))
  return Array.from(pages).sort((a, b) => a - b)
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

function modeMeta(mode: string) {
  if (mode === 'somatic_paired') {
    return {
      label: 'Somatic Paired',
      pill: 'bg-indigo-50 text-indigo-700 border-indigo-200/80 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-800/70',
    }
  }
  if (mode === 'somatic_tumoronly') {
    return {
      label: 'Somatic Tumor-Only',
      pill: 'bg-sky-50 text-sky-700 border-sky-200/80 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800/70',
    }
  }
  return {
    label: 'Germline',
    pill: 'bg-emerald-50 text-emerald-700 border-emerald-200/80 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/70',
  }
}

function statusMeta(st: string) {
  if (st === 'running') {
    return {
      label: 'Running',
      pill: 'bg-amber-50 text-amber-800 border-amber-200/80 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800/70',
      bar: 'bg-amber-400',
    }
  }
  if (st === 'finished') {
    return {
      label: 'Completed',
      pill: 'bg-emerald-50 text-emerald-800 border-emerald-200/80 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/70',
      bar: 'bg-emerald-400',
    }
  }
  if (st === 'error' || st === 'failed') {
    return {
      label: 'Failed',
      pill: 'bg-rose-50 text-rose-700 border-rose-200/80 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800/70',
      bar: 'bg-rose-400',
    }
  }
  if (st === 'queued' || st === 'stopping') {
    return {
      label: st === 'queued' ? 'Queued' : 'Stopping',
      pill: 'bg-sky-50 text-sky-700 border-sky-200/80 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800/70',
      bar: 'bg-sky-400',
    }
  }
  return {
    label: st,
    pill: 'bg-slate-100 text-slate-600 border-slate-200/80 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
    bar: 'bg-indigo-400',
  }
}

function parseUtcDate(iso: string): Date {
  const trimmed = (iso || '').trim()
  const normalized = /(Z|[+-]\d{2}:?\d{2})$/i.test(trimmed) ? trimmed : `${trimmed}Z`
  return new Date(normalized)
}

function formatDate(iso: string) {
  try {
    const dt = parseUtcDate(iso)
    if (Number.isNaN(dt.getTime())) return iso
    return dt.toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

function formatDuration(p: ProjectSummary): string {
  if (!p.started_at) return '—'
  const startMs = parseUtcDate(p.started_at).getTime()
  if (Number.isNaN(startMs)) return '—'
  const isActive = p.status === 'running' || p.status === 'queued'
  const endMs = p.finished_at
    ? parseUtcDate(p.finished_at).getTime()
    : isActive
      ? nowTick.value
      : NaN
  if (Number.isNaN(endMs)) return '—'
  const totalSec = Math.max(0, Math.floor((endMs - startMs) / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`
  if (m > 0) return `${m}m ${String(s).padStart(2, '0')}s`
  return `${s}s`
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          My Analysis
        </h1>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Monitor live runs, resume interrupted pipelines, and inspect unlocked genomic files &amp; reports.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-3">
        <UInput
          v-model="search"
          size="md"
          placeholder="Search name, workflow, status..."
          icon="i-lucide-search"
          class="w-72"
        />
        <UButton
          to="/"
          size="sm"
          icon="i-lucide-circle-plus"
          class="h-9 px-4 rounded-[10px] text-[13px] btn-primary-pro btn-press-bounce"
        >
          New Analysis
        </UButton>
      </div>
    </div>

    <div class="rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] overflow-hidden">
      <div v-if="loading" class="py-16 text-center text-sm text-slate-500">
        Loading analyses...
      </div>
      <div v-else-if="!filtered.length" class="py-16 text-center space-y-4">
        <div class="text-sm text-slate-500">No started analyses yet.</div>
        <UButton to="/" size="sm" icon="i-lucide-circle-plus" class="h-9 px-4 rounded-[10px] text-[13px] btn-primary-pro btn-press-bounce">
          Start your first analysis
        </UButton>
      </div>

      <div v-else class="overflow-x-auto">
        <table class="w-full text-left border-collapse">
          <thead>
            <tr class="border-b border-slate-200/75 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/40 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              <th class="py-3.5 pl-6 pr-4">Analysis</th>
              <th class="py-3.5 px-4">Workflow</th>
              <th class="py-3.5 px-4">Status</th>
              <th class="py-3.5 px-4">Progress</th>
              <th class="py-3.5 px-4">Started</th>
              <th class="py-3.5 px-4">Duration</th>
              <th class="py-3.5 pl-4 pr-6 text-right">Actions</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800/80 text-sm">
            <tr
              v-for="p in paginated"
              :key="p.id"
              class="group hover:bg-indigo-50/35 dark:hover:bg-slate-800/50 transition-colors"
            >
              <!-- Analysis Name & Stage -->
              <td class="py-4 pl-6 pr-4">
                <NuxtLink :to="`/projects/${p.id}`" class="block">
                  <div class="font-semibold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition-colors">
                    {{ p.name }}
                  </div>
                  <div class="text-xs font-mono text-slate-500 mt-0.5">
                    #{{ p.id }} &middot; {{ p.current_stage || 'initialized' }}
                  </div>
                </NuxtLink>
              </td>

              <!-- Workflow Pastel Pill -->
              <td class="py-4 px-4 whitespace-nowrap">
                <span
                  class="inline-flex items-center rounded-[10px] border px-2.5 py-1 text-xs font-semibold"
                  :class="modeMeta(p.analysis_mode).pill"
                >
                  {{ modeMeta(p.analysis_mode).label }}
                </span>
              </td>

              <!-- Status with GitHub Actions Spinner -->
              <td class="py-4 px-4 whitespace-nowrap">
                <span
                  class="inline-flex items-center gap-1.5 rounded-[10px] border px-2.5 py-1 text-xs font-semibold"
                  :class="statusMeta(p.status).pill"
                >
                  <span v-if="p.status === 'running'" class="relative inline-flex h-3.5 w-3.5 items-center justify-center">
                    <svg class="gh-actions-ring h-3.5 w-3.5 text-amber-500" viewBox="0 0 16 16" fill="none">
                      <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity="0.25" stroke-width="2" />
                      <path d="M14 8a6 6 0 0 0-6-6" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
                    </svg>
                    <span class="absolute h-1.5 w-1.5 rounded-full bg-amber-500" />
                  </span>
                  <span
                    v-else-if="p.status === 'finished'"
                    class="h-2 w-2 rounded-full bg-emerald-500"
                  />
                  <span
                    v-else-if="p.status === 'error' || p.status === 'failed'"
                    class="h-2 w-2 rounded-full bg-rose-500"
                  />
                  <span v-else class="h-2 w-2 rounded-full bg-sky-400" />
                  {{ statusMeta(p.status).label }}
                </span>
              </td>

              <!-- Progress Bar -->
              <td class="py-4 px-4">
                <div class="w-36">
                  <div class="flex justify-between text-[11px] font-mono text-slate-500 mb-1.5">
                    <span>{{ p.progress_pct }}%</span>
                  </div>
                  <div class="h-2 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      class="h-full rounded-full transition-all duration-300"
                      :class="statusMeta(p.status).bar"
                      :style="{ width: `${p.status === 'running' ? Math.max(p.progress_pct, 10) : p.progress_pct}%` }"
                    />
                  </div>
                </div>
              </td>

              <!-- Started Timestamp -->
              <td class="py-4 px-4 whitespace-nowrap text-xs font-mono text-slate-500">
                {{ formatDate(p.started_at || p.created_at) }}
              </td>

              <!-- Analysis Duration -->
              <td class="py-4 px-4 whitespace-nowrap text-xs font-mono text-slate-600 dark:text-slate-300">
                {{ formatDuration(p) }}
              </td>

              <!-- Actions -->
              <td class="py-4 pl-4 pr-6 whitespace-nowrap text-right">
                <div class="inline-flex items-center gap-2">
                  <UButton
                    :to="`/projects/${p.id}`"
                    size="sm"
                    variant="outline"
                    color="neutral"
                    class="h-8 px-3 rounded-[9px] text-xs btn-secondary-pro btn-press-bounce"
                  >
                    Open
                  </UButton>
                  <UButton
                    size="sm"
                    color="error"
                    variant="ghost"
                    icon="i-lucide-trash"
                    class="h-8 w-8 justify-center rounded-[9px] btn-press-bounce"
                    :loading="deletingId === p.id"
                    :disabled="p.status === 'running' || p.status === 'queued'"
                    @click="deleteProject(p.id)"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </table>

        <!-- Pagination Footer -->
        <div
          v-if="filtered.length > 0"
          class="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/75 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/30 px-6 py-3 text-xs text-slate-600 dark:text-slate-400"
        >
          <div class="flex items-center gap-3">
            <span>
              Showing
              <span class="font-semibold text-slate-800 dark:text-slate-200">{{ (currentPage - 1) * pageSize + 1 }}</span>–<span class="font-semibold text-slate-800 dark:text-slate-200">{{ Math.min(currentPage * pageSize, filtered.length) }}</span>
              of
              <span class="font-semibold text-slate-800 dark:text-slate-200">{{ filtered.length }}</span>
            </span>
            <label class="inline-flex items-center gap-1.5">
              <span>Rows:</span>
              <select
                v-model.number="pageSize"
                class="rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs text-slate-700 dark:text-slate-200 focus:outline-none"
              >
                <option :value="10">10</option>
                <option :value="25">25</option>
                <option :value="50">50</option>
              </select>
            </label>
          </div>
          <div v-if="totalPages > 1" class="inline-flex items-center gap-1">
            <UButton
              size="xs"
              variant="outline"
              color="neutral"
              icon="i-lucide-chevron-left"
              :disabled="currentPage <= 1"
              @click="page = Math.max(1, currentPage - 1)"
            />
            <template v-for="(n, idx) in pageNumbers" :key="n">
              <span
                v-if="idx > 0 && n - pageNumbers[idx - 1]! > 1"
                class="px-1 text-slate-400"
              >…</span>
              <UButton
                size="xs"
                :variant="n === currentPage ? 'solid' : 'ghost'"
                :color="n === currentPage ? 'primary' : 'neutral'"
                @click="page = n"
              >
                {{ n }}
              </UButton>
            </template>
            <UButton
              size="xs"
              variant="outline"
              color="neutral"
              icon="i-lucide-chevron-right"
              :disabled="currentPage >= totalPages"
              @click="page = Math.min(totalPages, currentPage + 1)"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
