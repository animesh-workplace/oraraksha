<script setup lang="ts">
useSeoMeta({
  title: 'Project Results — OraRaksha',
  robots: 'noindex, nofollow',
})
import type { DagEdge, DagNode } from '~/components/WorkflowLinkerGraph.vue'
import type { ProjectStats } from '~/components/ResultStatsGrid.vue'
import FastqViewer from '~/components/FastqViewer.vue'
import BamViewer from '~/components/BamViewer.vue'
import { useFileViewer } from '~/composables/useFileViewer'

interface WorkflowState {
  analysis_mode: string
  status: string
  retention_policy: string
  started_at?: string | null
  finished_at?: string | null
  counts: { fastqs: number; samples: number; patients: number }
  nodes: DagNode[]
  edges: DagEdge[]
}

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const project = ref<any>(null)
const wfState = ref<WorkflowState | null>(null)
const projectStats = ref<ProjectStats | null>(null)
const initialLoading = ref(true)
const statsLoading = ref(true)
const selectedStageId = ref<string>('fastqc')
const logLines = ref<string[]>([])
const autoScroll = ref(true)
const logBox = ref<HTMLElement | null>(null)

const busyAction = ref(false)

const wsConnected = ref(false)
let ws: WebSocket | null = null
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
let watchdogTimer: ReturnType<typeof setInterval> | null = null
let lastFrameAt = 0
let destroyed = false

const selectedNode = computed(() =>
  wfState.value?.nodes.find((n) => n.id === selectedStageId.value) || wfState.value?.nodes[0] || null,
)

// New file viewer drawer (replaces old Teleport side panel)
const {
  state: fileViewer,
  filteredGroups,
  openBrowser,
  closeBrowser,
  toggleGroup,
  isGroupExpanded,
  openViewer,
  closeViewer,
  closeAll,
  canGoPrev,
  canGoNext,
  goPrev,
  goNext,
  toggleFullscreen,
  downloadFile,
  openInFolder,
} = useFileViewer()

// Handle node selection - open browser drawer with node outputs
function onNodeSelect(id: string) {
  selectedStageId.value = id
  allFilesMenuOpen.value = false
  const node = wfState.value?.nodes.find(n => n.id === id)
  if (node) {
    openBrowser(projectId.value, project.value?.project?.directory || project.value?.directory || null, node.outputs || [])
  }
}

const allFilesMenuOpen = ref(false)
const logsDrawerOpen = ref(false)
const logsPopupHeight = ref(420)
const logsPopupWidth = ref(540)
const filesPopupHeight = ref(480)
const filesPopupWidth = ref(340)

interface SystemResources {
  cpu_pct: number
  cpu_cores: number
  mem_used_gb: number
  mem_total_gb: number
  mem_pct: number
}
const sysResources = ref<SystemResources | null>(null)
let resTimer: ReturnType<typeof setInterval> | null = null

async function fetchResources() {
  try {
    sysResources.value = await apiFetch<SystemResources>('/system/resources')
  } catch {
    // Non-fatal: keep last reading if endpoint is temporarily busy
  }
}

watch(logsDrawerOpen, (open) => {
  if (resTimer) {
    clearInterval(resTimer)
    resTimer = null
  }
  if (open) {
    fetchResources()
    resTimer = setInterval(fetchResources, 3000)
  }
})

const nowTick = ref(Date.now())
let clockTimer: ReturnType<typeof setInterval> | null = null

watch(
  () => project.value?.status,
  (st) => {
    if (clockTimer) {
      clearInterval(clockTimer)
      clockTimer = null
    }
    if (st === 'running' || st === 'queued') {
      nowTick.value = Date.now()
      clockTimer = setInterval(() => {
        nowTick.value = Date.now()
      }, 1000)
    }
  },
  { immediate: true },
)

function parseUtcMs(iso?: string | null): number {
  if (!iso) return NaN
  const trimmed = iso.trim()
  if (!trimmed) return NaN
  const normalized = /(Z|[+-]\d{2}:?\d{2})$/i.test(trimmed) ? trimmed : `${trimmed}Z`
  return Date.parse(normalized)
}

const totalDurationLabel = computed(() => {
  const wf = wfState.value
  const nodes = wf?.nodes || []
  const runStart = parseUtcMs(wf?.started_at)
  const nodeStarts = nodes
    .map((n) => parseUtcMs(n.started_at))
    .filter((t) => Number.isFinite(t))
  const minStart = Number.isFinite(runStart)
    ? runStart
    : nodeStarts.length
      ? Math.min(...nodeStarts)
      : NaN
  if (!Number.isFinite(minStart)) return null

  const isActive = project.value?.status === 'running' || project.value?.status === 'queued'
  let endMs: number
  if (isActive) {
    endMs = nowTick.value
  } else {
    const runFinish = parseUtcMs(wf?.finished_at)
    const nodeFinishes = nodes
      .map((n) => parseUtcMs(n.finished_at))
      .filter((t) => Number.isFinite(t))
    if (Number.isFinite(runFinish)) {
      endMs = runFinish
    } else if (nodeFinishes.length) {
      endMs = Math.max(...nodeFinishes)
    } else {
      return null
    }
  }
  const sec = Math.max(0, Math.floor((endMs - minStart) / 1000))
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  const s = sec % 60
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`
  if (m > 0) return `${m}m ${String(s).padStart(2, '0')}s`
  return `${s}s`
})

onUnmounted(() => {
  if (resTimer) {
    clearInterval(resTimer)
    resTimer = null
  }
  if (clockTimer) {
    clearInterval(clockTimer)
    clockTimer = null
  }
})

let activeResize: {
  target: 'logs' | 'files'
  axis: 'h' | 'w' | 'both'
  startX: number
  startY: number
  startW: number
  startH: number
} | null = null

function startPopupResize(target: 'logs' | 'files', axis: 'h' | 'w' | 'both', ev: PointerEvent) {
  if (!import.meta.client || ev.button !== 0) return
  ev.preventDefault()
  activeResize = {
    target,
    axis,
    startX: ev.clientX,
    startY: ev.clientY,
    startW: target === 'logs' ? logsPopupWidth.value : filesPopupWidth.value,
    startH: target === 'logs' ? logsPopupHeight.value : filesPopupHeight.value,
  }
  window.addEventListener('pointermove', onPopupResizeMove)
  window.addEventListener('pointerup', onPopupResizeUp)
}

function onPopupResizeMove(ev: PointerEvent) {
  if (!activeResize) return
  const maxH = Math.max(300, Math.round(window.innerHeight * 0.85))
  const maxW = Math.max(320, Math.round(window.innerWidth * 0.85))
  const dy = ev.clientY - activeResize.startY
  const dx = ev.clientX - activeResize.startX
  if (activeResize.axis === 'h' || activeResize.axis === 'both') {
    const nextH = Math.max(220, Math.min(maxH, activeResize.startH + dy))
    if (activeResize.target === 'logs') logsPopupHeight.value = nextH
    else filesPopupHeight.value = nextH
  }
  if (activeResize.axis === 'w' || activeResize.axis === 'both') {
    const deltaW = activeResize.target === 'logs' ? dx : -dx
    const minW = activeResize.target === 'logs' ? 320 : 260
    const nextW = Math.max(minW, Math.min(maxW, activeResize.startW + deltaW))
    if (activeResize.target === 'logs') logsPopupWidth.value = nextW
    else filesPopupWidth.value = nextW
  }
}

function onPopupResizeUp() {
  if (!activeResize) return
  activeResize = null
  window.removeEventListener('pointermove', onPopupResizeMove)
  window.removeEventListener('pointerup', onPopupResizeUp)
}
const allDagFileGroups = computed(() =>
  (wfState.value?.nodes || [])
    .filter((n) => (n.outputs?.length || 0) > 0)
    .map((n) => ({
      id: n.id,
      label: n.label,
      status: n.status,
      files: n.outputs || [],
    })),
)
const allDagFiles = computed(() => {
  const seen = new Set<string>()
  const out: string[] = []
  for (const g of allDagFileGroups.value) {
    for (const f of g.files) {
      if (!seen.has(f)) {
        seen.add(f)
        out.push(f)
      }
    }
  }
  return out
})

function openAllFilesSidebar() {
  allFilesMenuOpen.value = false
  selectedStageId.value = null
  openBrowser(projectId.value, project.value?.project?.directory || project.value?.directory || null, allDagFiles.value)
}

function openFileFromAllMenu(nodeId: string, filePath: string) {
  allFilesMenuOpen.value = false
  selectedStageId.value = nodeId
  openBrowser(projectId.value, project.value?.project?.directory || project.value?.directory || null, allDagFiles.value)
  fileViewer.browserSelectedPath = filePath
  openViewer(filePath, allDagFiles.value)
}

function openLogsDrawer() {
  allFilesMenuOpen.value = false
  logsDrawerOpen.value = !logsDrawerOpen.value
  if (logsDrawerOpen.value) {
    scrollLogs()
  }
}

watch(
  () => fileViewer.browserOpen || fileViewer.viewerOpen,
  (open) => {
    if (import.meta.client) {
      document.body.style.overflow = open ? 'hidden' : ''
    }
  },
)

function buildFallbackStats(wf: WorkflowState): ProjectStats {
  const work = wf.nodes.filter((n) => n.id !== 'inputs')
  const completed = work.filter((n) => n.status === 'completed').length
  const running = work.filter((n) => n.status === 'running').length
  const failed = work.filter((n) => n.status === 'failed').length
  const unlocked = work.reduce((acc, n) => acc + (n.outputs?.length || 0), 0)
  return {
    pipeline: {
      completed_stages: completed,
      running_stages: running,
      failed_stages: failed,
      total_stages: work.length,
      completion_pct: work.length ? Math.round((completed / work.length) * 100) : 0,
      unlocked_files: unlocked,
      stages: work.map((n) => ({
        id: n.id,
        label: n.label,
        status: n.status || 'queued',
        processed: n.processed_count || 0,
        total: n.total_items || 0,
        outputs: n.outputs?.length || 0,
        duration_sec: null,
      })),
    },
    fastqc: { total_reads: 0, total_reads_m: 0, avg_gc_pct: 0, pass_modules: 0, warn_modules: 0, fail_modules: 0, samples: [] },
    variants: { total_variants: 0, snv_count: 0, indel_count: 0, unique_genes: 0, consequences: [], top_genes: [], per_sample: [] },
    storage: { total_mb: 0, breakdown: [] },
  }
}

async function loadStats() {
  try {
    projectStats.value = await apiFetch<ProjectStats>(`/projects/${projectId.value}/stats`)
  } catch {
    if (wfState.value) {
      projectStats.value = buildFallbackStats(wfState.value)
    }
  } finally {
    statsLoading.value = false
  }
}

async function refreshState() {
  try {
    const [p, ws] = await Promise.all([
      apiFetch<any>(`/projects/${projectId.value}`),
      apiFetch<WorkflowState>(`/projects/${projectId.value}/workflow-state`),
      loadStats(),
    ])
    project.value = p
    wfState.value = ws
  } finally {
    initialLoading.value = false
  }
}

async function loadLogs() {
  try {
    const res = await apiFetch<{ lines: string[] }>(`/projects/${projectId.value}/logs/all`, {
      query: { tail: 400 },
    })
    logLines.value = res.lines
    scrollLogs()
  } catch {
    logLines.value = []
  }
}

function scrollLogs() {
  if (!autoScroll.value) return
  nextTick(() => {
    if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight
  })
}

function connectStream() {
  if (!import.meta.client || destroyed) return
  if (ws) {
    ws.onclose = null
    ws.close()
  }
  const config = useRuntimeConfig()
  const base = useApiBase()
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  // Behind parent Nginx (/oraraksha/api), connect WS over same host; on direct :8003, connect to API port
  const wsUrl = base.startsWith('/oraraksha')
    ? `${proto}//${window.location.host}${base}/projects/${projectId.value}/ws`
    : `${String(config.public.wsOrigin || 'ws://127.0.0.1:8004').replace(/\/+$/, '')}/api/projects/${projectId.value}/ws`
  const socket = new WebSocket(wsUrl)
  ws = socket

  socket.onopen = () => {
    wsConnected.value = true
    lastFrameAt = Date.now()
  }
  socket.onmessage = (ev: MessageEvent) => {
    lastFrameAt = Date.now()
    try {
      const msg = JSON.parse(ev.data) as any
      if (msg.type === 'heartbeat') return
      if (msg.type === 'snapshot') {
        if (msg.project) project.value = msg.project
        if (msg.workflow_state) wfState.value = msg.workflow_state
        if (Array.isArray(msg.logs)) {
          logLines.value = msg.logs
          scrollLogs()
        }
        return
      }
      if (msg.type === 'event') {
        if (msg.workflow_state) wfState.value = msg.workflow_state
        if (project.value && msg.project_status) {
          project.value = { ...project.value, status: msg.project_status }
        }
        loadStats()
        return
      }
      if (msg.type === 'log' && msg.line) {
        logLines.value.push(msg.line)
        if (logLines.value.length > 800) logLines.value.splice(0, logLines.value.length - 800)
        scrollLogs()
      }
    } catch {
      // ignore malformed frame
    }
  }
  socket.onclose = () => {
    wsConnected.value = false
    if (!destroyed) {
      reconnectTimer = setTimeout(connectStream, 2000)
    }
  }
  socket.onerror = () => {
    socket.close()
  }
}

onMounted(async () => {
  await Promise.all([refreshState(), loadLogs()])
  connectStream()
  watchdogTimer = setInterval(() => {
    const st = project.value?.status
    const active = st === 'queued' || st === 'running' || st === 'stopping'
    if (ws && wsConnected.value && active && lastFrameAt > 0 && Date.now() - lastFrameAt > 45_000) {
      ws.close()
    }
  }, 15_000)
})

onBeforeUnmount(() => {
  destroyed = true
  if (import.meta.client) {
    document.body.style.overflow = ''
    window.removeEventListener('pointermove', onPopupResizeMove)
    window.removeEventListener('pointerup', onPopupResizeUp)
  }
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (watchdogTimer) clearInterval(watchdogTimer)
  if (ws) {
    ws.onclose = null
    ws.close()
  }
})

async function stopRun() {
  busyAction.value = true
  try {
    await apiFetch(`/projects/${projectId.value}/stop`, { method: 'POST' })
    await refreshState()
  } finally {
    busyAction.value = false
  }
}

async function rerun(mode: 'fresh' | 'resume') {
  busyAction.value = true
  nowTick.value = Date.now()
  try {
    await apiFetch(`/projects/${projectId.value}/start`, {
      method: 'POST',
      body: JSON.stringify({
        mode,
        retention_policy: wfState.value?.retention_policy || 'keep_final_and_bams',
      }),
    })
    await refreshState()
    connectStream()
  } finally {
    busyAction.value = false
  }
}

const storageColors = ['#818cf8', '#38bdf8', '#34d399', '#fbbf24', '#f472b6', '#a78bfa', '#94a3b8']

const storageSegments = computed(() => {
  const st = projectStats.value?.storage
  if (!st || !st.total_mb || !st.breakdown?.length) return []
  return st.breakdown.map((item, idx) => ({
    ...item,
    pct: Math.max(2, Math.round((item.mb / st.total_mb) * 100)),
    color: storageColors[idx % storageColors.length],
  }))
})

const formattedTotalStorage = computed(() => {
  const mb = projectStats.value?.storage?.total_mb || 0
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`
})

function formatAnalysisMode(mode?: string): string {
  if (mode === 'somatic_paired') return 'Somatic Paired'
  if (mode === 'somatic_tumoronly') return 'Somatic Tumor-Only'
  if (mode === 'germline') return 'Germline'
  return (mode || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

function formatRetentionPolicy(policy?: string): string {
  if (policy === 'keep_all') return 'Keep All Files'
  if (policy === 'keep_final_and_bams') return 'Keep Final & BAMs'
  if (policy === 'final_only') return 'Final Outputs Only'
  return (policy || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

function statusColor(st?: string): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  if (st === 'running') return 'info'
  if (st === 'finished' || st === 'completed') return 'success'
  if (st === 'error' || st === 'failed') return 'error'
  if (st === 'queued' || st === 'stopping') return 'warning'
  return 'neutral'
}

onMounted(() => {
  window.addEventListener('keydown', onEsc)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEsc)
})
function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') closeAll()
}
</script>

<template>
  <div class="space-y-6">
    <!-- Top Run Summary Bar -->
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div class="space-y-1">
        <div class="flex items-center gap-2.5">
          <h1 class="text-xl font-bold text-slate-900 dark:text-white">
            {{ project?.name || `Run #${projectId}` }}
          </h1>
          <UBadge :color="statusColor(project?.status)" variant="subtle">
            {{ project?.status || 'loading' }}
          </UBadge>
          <span
            class="inline-block h-2.5 w-2.5 rounded-full transition-colors"
            :class="wsConnected ? 'bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.18)]' : 'bg-slate-400 dark:bg-slate-600 animate-pulse'"
            :title="wsConnected ? 'Live stream connected' : 'Reconnecting...'"
            aria-label="Live stream status"
          />
        </div>
        <div v-if="wfState" class="flex flex-wrap items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
          <span class="inline-flex items-center gap-1 rounded-md bg-indigo-50 dark:bg-indigo-950/60 px-2 py-0.5 font-medium text-indigo-700 dark:text-indigo-300 border border-indigo-200/70 dark:border-indigo-800/60">
            {{ formatAnalysisMode(wfState.analysis_mode) }}
          </span>
          <span class="inline-flex items-center gap-1.5 rounded-md bg-slate-100 dark:bg-slate-800/80 px-2 py-0.5 font-medium text-slate-700 dark:text-slate-300">
            <span>{{ wfState.counts.fastqs }} {{ wfState.counts.fastqs === 1 ? 'FASTQ' : 'FASTQs' }}</span>
            <span class="text-slate-400">&middot;</span>
            <span>{{ wfState.counts.samples }} {{ wfState.counts.samples === 1 ? 'Sample' : 'Samples' }}</span>
            <span class="text-slate-400">&middot;</span>
            <span>{{ wfState.counts.patients }} {{ wfState.counts.patients === 1 ? 'Patient' : 'Patients' }}</span>
          </span>
          <span class="inline-flex items-center gap-1 rounded-md bg-slate-100 dark:bg-slate-800/80 px-2 py-0.5 font-medium text-slate-700 dark:text-slate-300">
            Retention: {{ formatRetentionPolicy(wfState.retention_policy) }}
          </span>
          <template v-if="totalDurationLabel">
            <span class="inline-flex items-center gap-1 rounded-md bg-slate-100 dark:bg-slate-800/80 px-2 py-0.5 font-semibold text-slate-800 dark:text-slate-200">
              <UIcon name="i-lucide-clock" class="h-3.5 w-3.5 text-indigo-500" />
              {{ project?.status === 'running' || project?.status === 'queued' ? 'Elapsed' : 'Duration' }}: {{ totalDurationLabel }}
            </span>
          </template>
        </div>
      </div>

      <div class="flex items-center gap-2">
        <UButton
          v-if="project?.status === 'running' || project?.status === 'queued'"
          color="error"
          variant="soft"
          size="sm"
          icon="i-lucide-square"
          class="h-9 px-3.5 rounded-[10px] text-[13px] btn-press-bounce"
          :loading="busyAction"
          @click="stopRun"
        >
          Stop Run
        </UButton>
        <UButton
          v-else-if="project?.status !== 'finished' && project?.status !== 'completed'"
          size="sm"
          icon="i-lucide-rotate-cw"
          class="h-9 px-3.5 rounded-[10px] text-[13px] btn-primary-pro btn-press-bounce"
          :loading="busyAction"
          @click="rerun('resume')"
        >
          Resume
        </UButton>
        <UButton
          v-if="project?.status !== 'running' && project?.status !== 'queued'"
          variant="outline"
          color="neutral"
          size="sm"
          icon="i-lucide-refresh-cw"
          class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro btn-press-bounce"
          :loading="busyAction"
          @click="rerun('fresh')"
        >
          Fresh Re-run
        </UButton>
      </div>
    </div>

    <!-- Top Compact Workspace Footprint Segmented Bar -->
    <div
      v-if="projectStats && storageSegments.length"
      class="rounded-[18px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_6px_20px_-12px_rgba(30,41,59,0.08)] px-5 py-3.5 space-y-2.5"
    >
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="inline-flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
          <UIcon name="i-lucide-database" class="h-4 w-4 text-indigo-500" />
          <span>Workspace Footprint</span>
          <span class="font-mono text-indigo-600 dark:text-indigo-400">{{ formattedTotalStorage }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-3 text-[11px] font-mono text-slate-500">
          <span v-for="seg in storageSegments" :key="seg.name" class="inline-flex items-center gap-1.5">
            <span class="h-2 w-2 rounded-full" :style="{ backgroundColor: seg.color }" />
            <span>{{ seg.name }}: {{ seg.mb >= 1024 ? `${(seg.mb / 1024).toFixed(2)} GB` : `${seg.mb} MB` }}</span>
          </span>
        </div>
      </div>
      <div class="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
        <div
          v-for="seg in storageSegments"
          :key="seg.name"
          class="h-full transition-all duration-300"
          :style="{ width: `${seg.pct}%`, backgroundColor: seg.color }"
          :title="`${seg.name}: ${seg.mb} MB (${seg.pct}%)`"
        />
      </div>
    </div>

    <UAlert v-if="project?.error_message" color="error" variant="subtle" :title="project.error_message" class="rounded-[16px]" />

    <!-- Skeleton Loader while initial DAG / telemetry / outputs are loading -->
    <div v-if="initialLoading && !wfState" class="space-y-6 animate-pulse">
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <div class="flex items-center justify-between mb-4">
          <div class="h-4 w-48 rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-4 w-24 rounded bg-slate-200 dark:bg-slate-800" />
        </div>
        <div class="flex items-center justify-between gap-3 py-6">
          <div v-for="n in 5" :key="n" class="h-16 flex-1 rounded-xl bg-slate-100 dark:bg-slate-800/80 border border-slate-200/70 dark:border-slate-700/60" />
        </div>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div v-for="n in 3" :key="n" class="h-[220px] rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <div class="h-4 w-32 rounded bg-slate-200 dark:bg-slate-800" />
          <div class="h-32 w-full rounded-xl bg-slate-100 dark:bg-slate-800/70" />
        </div>
      </div>

      <div class="h-36 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <div class="h-4 w-40 rounded bg-slate-200 dark:bg-slate-800" />
        <div class="h-16 w-full rounded-xl bg-slate-100 dark:bg-slate-800/70" />
      </div>
    </div>

    <!-- Live Visual-Linker Parallel/Sequential Workflow DAG -->
    <WorkflowLinkerGraph
      v-if="wfState"
      :nodes="wfState.nodes"
      :edges="wfState.edges"
      :selected-id="selectedStageId"
      @select="onNodeSelect"
    />

    <!-- ECharts Clinical Genomics Telemetry & Results Bento Grid -->
    <div v-if="wfState && statsLoading && !projectStats" class="grid grid-cols-1 md:grid-cols-3 gap-4 animate-pulse">
      <div v-for="n in 3" :key="n" class="h-[220px] rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <div class="h-4 w-32 rounded bg-slate-200 dark:bg-slate-800" />
        <div class="h-32 w-full rounded-xl bg-slate-100 dark:bg-slate-800/70" />
      </div>
    </div>
    <ClientOnly>
      <ResultStatsGrid
        v-if="projectStats"
        :stats="projectStats"
      />
    </ClientOnly>

    <!-- Stage Outputs & Items -->
    <div v-if="selectedNode">
      <UCard>
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <div>
              <div class="font-semibold text-sm">{{ selectedNode.label }}</div>
              <div class="text-xs font-mono text-slate-500">
                {{ selectedNode.processed_count ?? 0 }} / {{ selectedNode.total_items }} {{ selectedNode.item_unit }} processed
                <span v-if="(selectedNode.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400">
                  &middot; {{ selectedNode.processing_count }} processing
                </span>
              </div>
            </div>
            <UBadge :color="statusColor(selectedNode.status)" variant="subtle" size="xs">
              {{ selectedNode.status }}
            </UBadge>
          </div>
        </template>

        <div class="space-y-4">
          <div v-if="selectedNode.items?.length">
            <div class="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Items ({{ selectedNode.item_unit }})
            </div>
            <div class="space-y-1.5 max-h-44 overflow-y-auto pr-1">
              <div
                v-for="item in selectedNode.items"
                :key="item.id"
                class="flex items-center justify-between gap-2 rounded-lg border border-slate-200/70 dark:border-slate-800 px-2.5 py-1.5 font-mono text-xs"
              >
                <span class="truncate">{{ item.id }}</span>
                <UBadge :color="statusColor(item.state)" variant="subtle" size="xs">{{ item.state }}</UBadge>
              </div>
            </div>
          </div>

          <div>
            <div class="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Unlocked Files ({{ selectedNode.outputs?.length || 0 }})
            </div>
            <div v-if="selectedNode.outputs?.length" class="space-y-1.5 max-h-72 overflow-y-auto pr-1">
              <button
                v-for="f in selectedNode.outputs"
                :key="f"
                type="button"
                class="w-full flex items-center justify-between gap-2 rounded-[14px] border border-slate-200/85 dark:border-slate-800 px-3.5 py-2.5 text-left text-xs font-mono hover:border-indigo-400 hover:bg-indigo-50/45 dark:hover:bg-indigo-950/30 transition cursor-pointer"
                @click="onNodeSelect(selectedNode.id); openViewer(f, selectedNode.outputs || [])"
              >
                <span class="truncate text-slate-800 dark:text-slate-100">{{ f }}</span>
                <UBadge :color="getFileKind(f) === 'table' ? 'primary' : getFileKind(f) === 'fastq' ? 'success' : getFileKind(f) === 'bam' ? 'info' : getFileKind(f) === 'html' ? 'purple' : 'neutral'" variant="soft" size="xs">{{ getFileKind(f).toUpperCase() }}</UBadge>
              </button>
            </div>
            <div v-else class="text-xs text-slate-500 py-4 text-center rounded-lg border border-dashed border-slate-200 dark:border-slate-800">
              Files unlock here automatically as this step completes.
            </div>
          </div>
        </div>
      </UCard>
    </div>

    <!-- Fixed Edge Docks: Logs (left edge) + Files (right edge) -->
    <Teleport to="body">
      <template v-if="wfState && !fileViewer.browserOpen && !fileViewer.viewerOpen">
        <!-- Click-away backdrop when either popup is open -->
        <div v-if="allFilesMenuOpen || logsDrawerOpen" class="fixed inset-0 z-30" @click="allFilesMenuOpen = false; logsDrawerOpen = false" />

        <!-- Left Edge: Snakemake Logs -->
        <div class="fixed left-0 top-1/2 -translate-y-1/2 z-40 flex items-center">
          <button
            type="button"
            class="w-10 h-28 flex flex-col items-center justify-between rounded-r-xl border border-l-0 border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-3 shadow-lg hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 transition-colors cursor-pointer btn-press-bounce"
            title="View real-time Snakemake console logs"
            @click="openLogsDrawer"
          >
            <UIcon name="i-lucide-terminal" class="h-4 w-4 text-emerald-500 shrink-0" />
            <span class="text-[11px] font-semibold [writing-mode:vertical-rl] rotate-180 tracking-wide">Logs</span>
            <span class="h-4 flex items-center justify-center">
              <span
                class="h-2.5 w-2.5 rounded-full"
                :class="project?.status === 'running' || project?.status === 'queued' ? 'bg-emerald-500 animate-pulse' : 'bg-slate-300 dark:bg-slate-600'"
              />
            </span>
          </button>

          <!-- Snakemake Real-Time Logs Popup Box (resizable width & height) -->
          <div
            v-if="logsDrawerOpen"
            class="relative z-40 ml-2 max-w-[85vw] max-h-[85vh] flex flex-col rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 shadow-2xl overflow-hidden"
            :style="{ width: `${logsPopupWidth}px`, height: `${logsPopupHeight}px` }"
          >
            <!-- Right edge width resize handle -->
            <div
              class="absolute top-0 right-0 bottom-3 w-2 cursor-ew-resize z-20 hover:bg-indigo-500/20 transition-colors"
              title="Drag to resize log width"
              @pointerdown="startPopupResize('logs', 'w', $event)"
            />
            <div class="shrink-0 flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <div class="flex items-center gap-2">
                <UIcon name="i-lucide-terminal" class="h-4 w-4 text-emerald-500 shrink-0" />
                <span class="text-xs font-semibold text-slate-900 dark:text-white">Snakemake Logs</span>
              </div>
              <div class="flex items-center gap-2.5">
                <button
                  type="button"
                  role="switch"
                  :aria-checked="autoScroll"
                  @click="autoScroll = !autoScroll"
                  class="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white cursor-pointer select-none"
                  title="Toggle automatic log scrolling"
                >
                  <span>Auto-scroll</span>
                  <span
                    class="relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors duration-200"
                    :class="autoScroll ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'"
                  >
                    <span
                      class="inline-block h-3 w-3 rounded-full bg-white shadow-sm transition-transform duration-200"
                      :class="autoScroll ? 'translate-x-3.5' : 'translate-x-0.5'"
                    />
                  </span>
                </button>
                <UButton size="xs" variant="ghost" color="neutral" icon="i-lucide-x" @click="logsDrawerOpen = false" class="btn-press-bounce" />
              </div>
            </div>

            <!-- Live CPU & Memory strip above Snakemake logs -->
            <div class="shrink-0 flex flex-wrap items-center justify-between gap-3 px-3.5 py-1.5 bg-slate-900 text-slate-300 border-b border-slate-800 font-mono text-[11px]">
              <div class="flex items-center gap-2 min-w-0">
                <UIcon name="i-lucide-cpu" class="h-3.5 w-3.5 text-sky-400 shrink-0" />
                <span>CPU</span>
                <div class="w-16 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="(sysResources?.cpu_pct || 0) >= 90 ? 'bg-rose-500' : (sysResources?.cpu_pct || 0) >= 70 ? 'bg-amber-400' : 'bg-emerald-400'"
                    :style="{ width: `${Math.min(100, sysResources?.cpu_pct || 0)}%` }"
                  />
                </div>
                <span class="text-slate-100">{{ sysResources ? `${sysResources.cpu_pct.toFixed(1)}%` : '--' }}</span>
                <span v-if="sysResources" class="text-slate-500">({{ sysResources.cpu_cores }}c)</span>
              </div>
              <div class="flex items-center gap-2 min-w-0">
                <UIcon name="i-lucide-memory-stick" class="h-3.5 w-3.5 text-indigo-400 shrink-0" />
                <span>RAM</span>
                <div class="w-16 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="(sysResources?.mem_pct || 0) >= 90 ? 'bg-rose-500' : (sysResources?.mem_pct || 0) >= 70 ? 'bg-amber-400' : 'bg-indigo-400'"
                    :style="{ width: `${Math.min(100, sysResources?.mem_pct || 0)}%` }"
                  />
                </div>
                <span class="text-slate-100">
                  {{ sysResources && sysResources.mem_total_gb > 0 ? `${sysResources.mem_used_gb.toFixed(1)}/${sysResources.mem_total_gb.toFixed(1)} GB` : '--' }}
                </span>
                <span v-if="sysResources && sysResources.mem_total_gb > 0" class="text-slate-500">({{ sysResources.mem_pct.toFixed(0) }}%)</span>
              </div>
            </div>

            <div
              ref="logBox"
              class="flex-1 min-h-0 overflow-y-auto bg-slate-950 text-slate-100 p-3 font-mono text-xs leading-relaxed"
            >
              <div v-if="!logLines.length" class="text-slate-500">Waiting for log output...</div>
              <div v-for="(line, i) in logLines" :key="i" class="whitespace-pre-wrap break-all">
                <span class="select-none text-slate-600 mr-3">{{ String(i + 1).padStart(4, ' ') }}</span>{{ line }}
              </div>
            </div>

            <!-- Bottom height & bottom-right corner resize handles -->
            <div class="relative shrink-0 h-3 bg-slate-900 border-t border-slate-800 flex items-center justify-center select-none">
              <div
                class="flex-1 h-full flex items-center justify-center cursor-ns-resize hover:bg-slate-800 transition-colors"
                title="Drag to resize log height"
                @pointerdown="startPopupResize('logs', 'h', $event)"
              >
                <span class="w-10 h-1 rounded-full bg-slate-600" />
              </div>
              <div
                class="w-4 h-full cursor-nwse-resize hover:bg-indigo-500/40 transition-colors"
                title="Drag to resize width & height"
                @pointerdown="startPopupResize('logs', 'both', $event)"
              />
            </div>
          </div>
        </div>

        <!-- Right Edge: All Files -->
        <div class="fixed right-0 top-1/2 -translate-y-1/2 z-40 flex items-center">
          <!-- Files Popup Menu (grouped by DAG element, resizable width & height) -->
          <div
            v-if="allFilesMenuOpen"
            class="relative z-40 mr-2 max-w-[85vw] max-h-[85vh] flex flex-col rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 shadow-2xl overflow-hidden"
            :style="{ width: `${filesPopupWidth}px`, height: `${filesPopupHeight}px` }"
          >
            <!-- Left edge width resize handle -->
            <div
              class="absolute top-0 left-0 bottom-3 w-2 cursor-ew-resize z-20 hover:bg-indigo-500/20 transition-colors"
              title="Drag to resize files width"
              @pointerdown="startPopupResize('files', 'w', $event)"
            />
            <div class="shrink-0 flex items-center justify-between gap-2 px-3.5 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <div class="flex items-center gap-2 min-w-0">
                <UIcon name="i-lucide-files" class="h-4 w-4 text-indigo-500 shrink-0" />
                <span class="text-xs font-semibold text-slate-900 dark:text-white">All Pipeline Files</span>
                <span class="text-[11px] font-mono text-slate-500">({{ allDagFiles.length }})</span>
              </div>
              <UButton
                v-if="allDagFiles.length"
                size="xs"
                color="primary"
                variant="soft"
                @click="openAllFilesSidebar"
                class="btn-press-bounce"
              >
                Open All
              </UButton>
            </div>

            <div class="flex-1 min-h-0 overflow-y-auto p-2.5 space-y-2.5">
              <div v-if="!allDagFileGroups.length" class="py-8 text-center text-xs text-slate-500">
                No unlocked files yet.
              </div>
              <div
                v-for="group in allDagFileGroups"
                :key="group.id"
                class="rounded-xl border border-slate-200/80 dark:border-slate-800 overflow-hidden"
              >
                <button
                  type="button"
                  class="w-full flex items-center justify-between gap-2 px-3 py-2 bg-slate-50/80 dark:bg-slate-900/80 hover:bg-slate-100 dark:hover:bg-slate-800 text-left cursor-pointer"
                  @click="onNodeSelect(group.id)"
                >
                  <span class="text-xs font-semibold text-slate-800 dark:text-slate-100 truncate">{{ group.label }}</span>
                  <span class="text-[11px] font-mono text-slate-500 bg-white dark:bg-slate-800 px-1.5 py-0.5 rounded-full border border-slate-200/70 dark:border-slate-700 shrink-0">
                    {{ group.files.length }}
                  </span>
                </button>
                <div class="divide-y divide-slate-100 dark:divide-slate-800/70">
                  <button
                    v-for="f in group.files"
                    :key="f"
                    type="button"
                    class="w-full flex items-center justify-between gap-2 px-3 py-1.5 text-left hover:bg-indigo-50/50 dark:hover:bg-indigo-950/30 transition-colors cursor-pointer"
                    @click="openFileFromAllMenu(group.id, f)"
                  >
                    <span class="truncate font-mono text-[11px] text-slate-700 dark:text-slate-300">{{ f.split('/').pop() || f }}</span>
                    <UIcon name="i-lucide-chevron-right" class="h-3.5 w-3.5 text-slate-400 shrink-0" />
                  </button>
                </div>
              </div>
            </div>

            <!-- Bottom height & bottom-left corner resize handles -->
            <div class="relative shrink-0 h-3 bg-slate-100 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-800 flex items-center justify-center select-none">
              <div
                class="w-4 h-full cursor-nesw-resize hover:bg-indigo-500/30 transition-colors"
                title="Drag to resize width & height"
                @pointerdown="startPopupResize('files', 'both', $event)"
              />
              <div
                class="flex-1 h-full flex items-center justify-center cursor-ns-resize hover:bg-slate-200 dark:hover:bg-slate-800 transition-colors"
                title="Drag to resize files height"
                @pointerdown="startPopupResize('files', 'h', $event)"
              >
                <span class="w-10 h-1 rounded-full bg-slate-400 dark:bg-slate-600" />
              </div>
            </div>
          </div>

          <button
            type="button"
            class="w-10 h-28 flex flex-col items-center justify-between rounded-l-xl border border-r-0 border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-3 shadow-lg hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 transition-colors cursor-pointer btn-press-bounce"
            title="Browse all available pipeline files"
            @click="logsDrawerOpen = false; allFilesMenuOpen = !allFilesMenuOpen"
          >
            <UIcon name="i-lucide-folder-tree" class="h-4 w-4 text-indigo-500 shrink-0" />
            <span class="text-[11px] font-semibold [writing-mode:vertical-rl] rotate-180 tracking-wide">Files</span>
            <span class="h-4 min-w-5 flex items-center justify-center rounded-full bg-indigo-100 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300 px-1 text-[10px] font-mono font-semibold">
              {{ allDagFiles.length }}
            </span>
          </button>
        </div>
      </template>
    </Teleport>

    <!-- File Browser Drawer (View 1) - Right-aligned slide-over -->
    <Teleport to="body">
      <Transition name="drawer-slide" :duration="250">
      <div v-if="fileViewer.browserOpen && !fileViewer.viewerOpen" class="fixed inset-0 z-50" @click.self="closeBrowser">
        <!-- Backdrop -->
        <div class="absolute inset-0 bg-slate-950/30 backdrop-blur-sm" @click="closeBrowser" />
        <!-- Drawer Shell -->
        <div
          class="drawer-panel absolute right-0 top-0 bottom-0 h-full overflow-hidden w-full max-w-[75vw] min-w-[680px] bg-white dark:bg-slate-950 shadow-2xl flex flex-col"
          :class="{ 'w-full max-w-full min-w-0': fileViewer.viewerFullscreen }"
        >
          <!-- View 1: Node File Browser Header -->
          <div class="shrink-0 z-10 flex items-center justify-between px-4 py-3 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950">
            <div class="flex items-center gap-3 min-w-0">
              <UIcon name="i-lucide-folder-tree" class="h-5 w-5 text-indigo-500 flex-shrink-0" />
              <div class="min-w-0">
                <div class="font-semibold text-slate-900 dark:text-white truncate">{{ selectedStageId ? (selectedNode?.label || 'Node Outputs') : 'All Pipeline Outputs' }}</div>
                <div class="text-xs text-slate-500 font-mono">{{ fileViewer.browserFiles.length }} files</div>
              </div>
            </div>
            <div class="flex items-center gap-2">
              <UButton v-if="fileViewer.viewerFullscreen" size="xs" variant="ghost" color="neutral" icon="i-lucide-minimize-2" @click="toggleFullscreen" class="btn-press-bounce" />
              <UButton size="xs" variant="ghost" color="neutral" icon="i-lucide-x" @click="closeAll" class="btn-press-bounce" />
            </div>
          </div>

          <!-- View 1 Content -->
          <div class="flex-1 min-h-0 overflow-hidden flex flex-col">
            <!-- Filter Toolbar -->
            <div class="shrink-0 flex flex-wrap items-center gap-2 px-4 py-2.5 border-b border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-slate-950">
              <div class="relative flex-1 min-w-[200px] max-w-[300px]">
                <UIcon name="i-lucide-search" class="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  v-model="fileViewer.browserFilter"
                  placeholder="Filter files..."
                  class="w-full pl-9 pr-3 py-1.5 text-sm rounded-[10px] border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                />
              </div>
              <select
                v-model="fileViewer.browserFilterKind"
                aria-label="Filter file type"
                class="w-[150px] px-3 py-1.5 text-sm rounded-[10px] border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
              >
                <option value="all">All Types</option>
                <option value="fastq">FASTQ</option>
                <option value="bam">BAM</option>
                <option value="table">Tables</option>
                <option value="html">HTML</option>
                <option value="pdf">PDF</option>
                <option value="other">Other</option>
              </select>
            </div>

            <!-- File List (Scrollable) -->
            <div class="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3">
              <div v-if="fileViewer.browserFiles.length === 0" class="text-center py-12 text-slate-500">
                <UIcon name="i-lucide-folder-open" class="h-12 w-12 mx-auto mb-3 text-slate-300 dark:text-slate-600" />
                <p>No output files found for this node.</p>
              </div>
              <template v-else-if="filteredGroups().length > 0">
                <div v-for="group in filteredGroups()" :key="group.kind" class="border border-slate-200/80 dark:border-slate-800 rounded-[16px] overflow-hidden bg-white/50 dark:bg-slate-900/50">
                  <!-- Collapsible Group Header -->
                  <button
                    type="button"
                    class="w-full flex items-center justify-between gap-3 px-4 py-3 bg-slate-50/50 dark:bg-slate-900/50 hover:bg-slate-100/50 dark:hover:bg-slate-800/50 transition-colors cursor-pointer"
                    @click="toggleGroup(group.kind)"
                  >
                    <div class="flex items-center gap-2.5 min-w-0">
                      <UIcon
                        :name="isGroupExpanded(group.kind) ? 'i-lucide-chevron-down' : 'i-lucide-chevron-right'"
                        class="h-4 w-4 text-slate-500 flex-shrink-0 transition-transform duration-200"
                      />
                      <UIcon
                        :name="group.kind === 'fastq' ? 'i-lucide-file-text' : group.kind === 'bam' ? 'i-lucide-file-code' : group.kind === 'table' ? 'i-lucide-table' : group.kind === 'html' ? 'i-lucide-file-code-2' : group.kind === 'pdf' ? 'i-lucide-file-type' : 'i-lucide-file'"
                        class="h-5 w-5 text-indigo-500 flex-shrink-0"
                      />
                      <span class="font-semibold text-slate-900 dark:text-white truncate">{{ group.label }}</span>
                      <span class="text-xs font-mono text-slate-500 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded-full">{{ group.files.length }}</span>
                    </div>
                  </button>

                  <!-- Group Files (Collapsible) -->
                  <div v-show="isGroupExpanded(group.kind)" class="divide-y divide-slate-200/50 dark:divide-slate-800/50">
                    <button
                      v-for="file in group.files"
                      :key="file.path"
                      type="button"
                      class="w-full flex items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-indigo-50/40 dark:hover:bg-indigo-950/30 transition-colors cursor-pointer"
                      :class="{ 'bg-indigo-50/60 dark:bg-indigo-950/40': fileViewer.browserSelectedPath === file.path }"
                      @click="fileViewer.browserSelectedPath = file.path; openViewer(file.path, filteredGroups().flatMap(g => g.files.map(x => x.path)))"
                    >
                      <div class="flex items-center gap-3 min-w-0 flex-1">
                        <UIcon
                          :name="file.kind === 'fastq' ? 'i-lucide-file-text' : file.kind === 'bam' ? 'i-lucide-file-code' : file.kind === 'table' ? 'i-lucide-table' : file.kind === 'html' ? 'i-lucide-file-code-2' : file.kind === 'pdf' ? 'i-lucide-file-type' : 'i-lucide-file'"
                          :class="['h-4 w-4 flex-shrink-0', file.kind === 'fastq' ? 'text-emerald-500' : file.kind === 'bam' ? 'text-sky-500' : file.kind === 'table' ? 'text-indigo-500' : file.kind === 'html' ? 'text-purple-500' : file.kind === 'pdf' ? 'text-red-500' : 'text-slate-500']"
                        />
                        <span class="truncate font-mono text-xs text-slate-800 dark:text-slate-100">{{ file.name }}</span>
                      </div>
                      <div class="flex items-center gap-2 flex-shrink-0">
                        <UBadge :variant="fileViewer.browserSelectedPath === file.path ? 'solid' : 'soft'" :color="file.kind === 'table' ? 'primary' : file.kind === 'fastq' ? 'success' : file.kind === 'bam' ? 'info' : file.kind === 'html' ? 'purple' : file.kind === 'pdf' ? 'error' : 'neutral'" size="xs">{{ file.kind.toUpperCase() }}</UBadge>
                        <UIcon name="i-lucide-chevron-right" class="h-4 w-4 text-slate-400" />
                      </div>
                    </button>
                  </div>
                </div>
              </template>
              <div v-else class="text-center py-8 text-slate-500">
                No files match the current filter.
              </div>
            </div>
          </div>
        </div>
      </div>
      </Transition>
    </Teleport>

    <!-- Full-Area File Viewer Drawer (View 2) - Replaces browser when file opened -->
    <Teleport to="body">
      <Transition name="drawer-slide" :duration="250">
      <div v-if="fileViewer.viewerOpen" class="fixed inset-0 z-50" @click.self="closeAll">
        <!-- Backdrop -->
        <div class="absolute inset-0 bg-slate-950/30 backdrop-blur-sm" @click="closeAll" />
        <!-- Viewer Shell -->
        <div
          class="drawer-panel absolute right-0 top-0 bottom-0 w-full max-w-[75vw] min-w-[680px] bg-white dark:bg-slate-950 shadow-2xl flex flex-col"
          :class="{ 'w-full max-w-full min-w-0': fileViewer.viewerFullscreen }"
        >
          <!-- Sticky Top Bar -->
          <div class="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-950/95 backdrop-blur-sm">
            <!-- Back Button -->
            <UButton
              size="xs"
              variant="ghost"
              color="neutral"
              icon="i-lucide-arrow-left"
              @click="closeViewer"
              class="btn-press-bounce"
            >
              Back
            </UButton>

            <!-- Breadcrumb / File Path -->
            <div class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
              <UIcon
                :name="fileViewer.viewerKind === 'fastq' ? 'i-lucide-file-text' : fileViewer.viewerKind === 'bam' ? 'i-lucide-file-code' : fileViewer.viewerKind === 'table' ? 'i-lucide-table' : fileViewer.viewerKind === 'html' ? 'i-lucide-file-code-2' : fileViewer.viewerKind === 'pdf' ? 'i-lucide-file-type' : 'i-lucide-file'"
                :class="['h-4 w-4 flex-shrink-0', fileViewer.viewerKind === 'fastq' ? 'text-emerald-500' : fileViewer.viewerKind === 'bam' ? 'text-sky-500' : fileViewer.viewerKind === 'table' ? 'text-indigo-500' : fileViewer.viewerKind === 'html' ? 'text-purple-500' : fileViewer.viewerKind === 'pdf' ? 'text-red-500' : 'text-slate-500']"
              />
              <span class="truncate font-mono text-xs text-slate-700 dark:text-slate-300 max-w-[300px]">{{ fileViewer.viewerPath }}</span>
            </div>

            <!-- File Counter + Prev/Next -->
            <div class="flex items-center gap-2">
              <span class="text-xs text-slate-500 font-mono hidden sm:block">
                {{ fileViewer.viewerHistoryIndex + 1 }} / {{ fileViewer.viewerHistory.length }}
              </span>
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                icon="i-lucide-chevron-left"
                @click="goPrev"
                :disabled="!canGoPrev()"
                class="btn-press-bounce"
              />
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                icon="i-lucide-chevron-right"
                @click="goNext"
                :disabled="!canGoNext()"
                class="btn-press-bounce"
              />
            </div>

            <!-- Actions -->
            <div class="flex items-center gap-1.5">
              <UButton
                size="xs"
                variant="outline"
                color="neutral"
                icon="i-lucide-folder-open"
                @click="openInFolder(fileViewer.viewerPath!)"
                class="h-7 px-2.5 btn-press-bounce"
              >
                Open Folder
              </UButton>
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                :icon="fileViewer.viewerFullscreen ? 'i-lucide-minimize-2' : 'i-lucide-maximize-2'"
                @click="toggleFullscreen"
                class="h-7 px-2 btn-press-bounce"
              />
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                icon="i-lucide-x"
                @click="closeAll"
                class="h-7 px-2 btn-press-bounce"
              />
            </div>
          </div>

          <!-- Viewer Content Area (100% remaining height/width) -->
          <div class="flex-1 min-h-0 overflow-hidden relative">
            <!-- Loading State -->
            <div v-if="fileViewer.viewerLoading" class="absolute inset-0 flex items-center justify-center bg-white/80 dark:bg-slate-950/80 z-10">
              <div class="text-center">
                <UIcon name="i-lucide-loader-2" class="h-8 w-8 mx-auto mb-2 text-indigo-500 animate-spin" />
                <p class="text-slate-600 dark:text-slate-400">Loading preview...</p>
              </div>
            </div>

            <!-- Error State -->
            <div v-else-if="fileViewer.viewerError" class="absolute inset-0 flex items-center justify-center p-6">
              <div class="text-center max-w-md">
                <UIcon name="i-lucide-alert-triangle" class="h-12 w-12 mx-auto mb-3 text-amber-500" />
                <p class="text-slate-700 dark:text-slate-300">{{ fileViewer.viewerError }}</p>
                <UButton size="sm" color="primary" class="mt-4 btn-press-bounce" @click="closeViewer">Close</UButton>
              </div>
            </div>

            <!-- FASTQ Preview -->
            <div v-else-if="fileViewer.viewerKind === 'fastq' && fileViewer.viewerContent" class="absolute inset-0 p-4">
              <FastqViewer
                :project-id="fileViewer.projectId"
                :project-dir="fileViewer.projectDir"
                :path="fileViewer.viewerPath!"
                :lines="100"
                class="h-full w-full"
              />
            </div>

            <!-- BAM Preview -->
            <div v-else-if="fileViewer.viewerKind === 'bam' && fileViewer.viewerContent" class="absolute inset-0 p-4">
              <BamViewer
                :project-id="fileViewer.projectId"
                :project-dir="fileViewer.projectDir"
                :path="fileViewer.viewerPath!"
                :lines="100"
                class="h-full w-full"
              />
            </div>

            <!-- Table Preview (CSV/TSV/VCF/BED) -->
            <div v-else-if="fileViewer.viewerKind === 'table' && fileViewer.viewerContent" class="absolute inset-0 p-4">
              <div class="h-full w-full overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
                <table class="w-full text-xs font-mono">
                  <thead class="sticky top-0 bg-slate-100 dark:bg-slate-800 z-10">
                    <tr>
                      <th v-for="col in fileViewer.viewerContent.columns" :key="col" class="px-2 py-1 text-left font-semibold text-slate-700 dark:text-slate-300 border-b border-slate-200 dark:border-slate-700">{{ col }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(row, ri) in fileViewer.viewerContent.rows" :key="ri" :class="ri % 2 === 0 ? 'bg-white dark:bg-slate-950' : 'bg-slate-50 dark:bg-slate-900'">
                      <td v-for="col in fileViewer.viewerContent.columns" :key="col" class="px-2 py-1 border-b border-slate-100 dark:border-slate-800 text-slate-800 dark:text-slate-200">{{ row[col] ?? '' }}</td>
                    </tr>
                  </tbody>
                </table>
                <div class="sticky bottom-0 bg-white/95 dark:bg-slate-950/95 backdrop-blur-sm border-t border-slate-200 dark:border-slate-800 px-3 py-2 text-xs text-slate-500">
                  Showing {{ fileViewer.viewerContent.rows.length }} rows
                </div>
              </div>
            </div>

            <!-- HTML Preview -->
            <div v-else-if="fileViewer.viewerKind === 'html' && fileViewer.viewerContent" class="absolute inset-0">
              <iframe
                :src="fileViewer.viewerContent.url"
                class="w-full h-full border-0"
              />
            </div>

            <!-- PDF Preview -->
            <div v-else-if="fileViewer.viewerKind === 'pdf' && fileViewer.viewerContent" class="absolute inset-0">
              <iframe
                :src="fileViewer.viewerContent.url"
                class="w-full h-full border-0"
              />
            </div>

            <!-- Other Files (Open Folder) -->
            <div v-else-if="fileViewer.viewerKind === 'other' && fileViewer.viewerContent" class="absolute inset-0 flex items-center justify-center p-6">
              <div class="text-center max-w-md">
                <UIcon name="i-lucide-file" class="h-16 w-16 mx-auto mb-4 text-slate-400" />
                <p class="text-slate-700 dark:text-slate-300 mb-4">Preview not available for this file type.</p>
                <UButton size="md" color="primary" icon="i-lucide-folder-open" class="btn-press-bounce" @click="openInFolder(fileViewer.viewerPath!)">Open Folder</UButton>
              </div>
            </div>

            <!-- Empty State -->
            <div v-else class="absolute inset-0 flex items-center justify-center text-slate-500">
              No preview available.
            </div>
          </div>
        </div>
      </div>
      </Transition>
    </Teleport>
  </div>
</template>
