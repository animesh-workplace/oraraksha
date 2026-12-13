<script setup lang="ts">
useSeoMeta({
  title: 'Project Results — OraRaksha',
  robots: 'noindex, nofollow',
})
import type { DagEdge, DagNode } from '~/components/WorkflowLinkerGraph.vue'
import type { ProjectStats } from '~/components/ResultStatsGrid.vue'
import FastqViewer from '~/components/FastqViewer.vue'
import BamViewer from '~/components/BamViewer.vue'

interface WorkflowState {
  analysis_mode: string
  status: string
  retention_policy: string
  counts: { fastqs: number; samples: number; patients: number }
  nodes: DagNode[]
  edges: DagEdge[]
}

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const project = ref<any>(null)
const wfState = ref<WorkflowState | null>(null)
const projectStats = ref<ProjectStats | null>(null)
const selectedStageId = ref<string>('fastqc')
const logScope = ref<'stage' | 'all'>('all')
const logLines = ref<string[]>([])
const autoScroll = ref(true)
const logBox = ref<HTMLElement | null>(null)

const busyAction = ref(false)

const wsConnected = ref(false)
let ws: WebSocket | null = null
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
let destroyed = false

// Side panel state for node file preview
const sidePanelOpen = ref(false)
const sidePanelFiles = ref<string[]>([])
const sidePanelPreviewPath = ref<string | null>(null)
const sidePanelFileKind = ref<'fastq' | 'bam' | 'pdf' | 'html' | 'table' | 'download'>('download')
const sidePanelTableCols = ref<string[]>([])
const sidePanelTableRows = ref<Record<string, string>[]>([])
const sidePanelTableLoading = ref(false)
const sidePanelTableQuery = ref('')
const sidePanelFolderError = ref<string | null>(null)

const selectedNode = computed(() =>
  wfState.value?.nodes.find((n) => n.id === selectedStageId.value) || wfState.value?.nodes[0] || null,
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
  }
}

async function refreshState() {
  const [p, ws] = await Promise.all([
    apiFetch<any>(`/projects/${projectId.value}`),
    apiFetch<WorkflowState>(`/projects/${projectId.value}/workflow-state`),
  ])
  project.value = p
  wfState.value = ws
  await loadStats()
}

async function loadLogs() {
  const target = logScope.value === 'all' ? 'all' : (selectedStageId.value || 'all')
  try {
    const res = await apiFetch<{ lines: string[] }>(`/projects/${projectId.value}/logs/${target}`, {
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
  }
  socket.onmessage = (ev: MessageEvent) => {
    try {
      const msg = JSON.parse(ev.data) as any
      if (msg.type === 'heartbeat') return
      if (msg.type === 'snapshot') {
        if (msg.project) project.value = msg.project
        if (msg.workflow_state) wfState.value = msg.workflow_state
        if (Array.isArray(msg.logs) && logScope.value === 'all') {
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
        if (logScope.value === 'all' || msg.stage === selectedStageId.value) {
          logLines.value.push(msg.line)
          if (logLines.value.length > 800) logLines.value.splice(0, logLines.value.length - 800)
          scrollLogs()
        }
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
  await refreshState()
  await loadLogs()
  connectStream()
})

onBeforeUnmount(() => {
  destroyed = true
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (ws) {
    ws.onclose = null
    ws.close()
  }
})

watch([selectedStageId, logScope], () => {
  loadLogs()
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

function statusColor(st?: string): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  if (st === 'running') return 'info'
  if (st === 'finished' || st === 'completed') return 'success'
  if (st === 'error' || st === 'failed') return 'error'
  if (st === 'queued' || st === 'stopping') return 'warning'
  return 'neutral'
}

function getFileKind(path: string): 'fastq' | 'bam' | 'pdf' | 'html' | 'table' | 'download' {
  const low = path.toLowerCase()
  if (low.endsWith('.fastq.gz') || low.endsWith('.fastq') || low.endsWith('.fq.gz') || low.endsWith('.fq')) return 'fastq'
  if (low.endsWith('.bam')) return 'bam'
  if (low.endsWith('.pdf')) return 'pdf'
  if (low.endsWith('.html')) return 'html'
  if (low.endsWith('.csv') || low.endsWith('.tsv') || low.endsWith('.vcf') || low.endsWith('.vcf.gz') || low.endsWith('.bed')) return 'table'
  return 'download'
}

function onNodeSelect(id: string) {
  selectedStageId.value = id
  const node = wfState.value?.nodes.find(n => n.id === id)
  if (node) {
    sidePanelFiles.value = node.outputs || []
    sidePanelOpen.value = true
    sidePanelPreviewPath.value = null
    sidePanelTableQuery.value = ''
    sidePanelTableCols.value = []
    sidePanelTableRows.value = []
    sidePanelFolderError.value = null
  }
}

async function loadSidePanelTable() {
  if (!sidePanelPreviewPath.value || sidePanelFileKind.value !== 'table') return
  sidePanelTableLoading.value = true
  try {
    const data = await apiFetch<{ columns: string[]; rows: Record<string, string>[] }>(
      `/projects/${projectId.value}/preview/table`,
      { query: { path: sidePanelPreviewPath.value, limit: 200, q: sidePanelTableQuery.value } },
    )
    sidePanelTableCols.value = data.columns
    sidePanelTableRows.value = data.rows
  } finally {
    sidePanelTableLoading.value = false
  }
}

function previewInPanel(path: string) {
  sidePanelPreviewPath.value = path
  sidePanelFileKind.value = getFileKind(path)
  if (sidePanelFileKind.value === 'table') {
    loadSidePanelTable()
  }
}

async function openSidePanelFolder() {
  if (!sidePanelPreviewPath.value || !project.value?.project?.directory) return
  sidePanelFolderError.value = null
  const tauri = (window as any).__TAURI__
  if (tauri?.core?.invoke) {
    try {
      await tauri.core.invoke('open_file_location', {
        projectDir: project.value.project.directory,
        relPath: sidePanelPreviewPath.value,
      })
    } catch (e: any) {
      const msg = e?.message || String(e)
      console.error('open_file_location failed:', msg)
      sidePanelFolderError.value = msg
    }
  }
}

const isDesktopApp = computed(() => import.meta.client && Boolean((window as any).__TAURI__?.core?.invoke))

const sidePanelFileUrl = computed(() => {
  if (!sidePanelPreviewPath.value) return ''
  return `${useApiBase()}/projects/${projectId.value}/files/${sidePanelPreviewPath.value}`
})

function closeSidePanel() {
  sidePanelOpen.value = false
  sidePanelPreviewPath.value = null
  sidePanelTableCols.value = []
  sidePanelTableRows.value = []
  sidePanelTableQuery.value = ''
  sidePanelFolderError.value = null
}

onMounted(() => {
  window.addEventListener('keydown', onEsc)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEsc)
})
function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') closeSidePanel()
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
          <UBadge :color="wsConnected ? 'success' : 'neutral'" variant="subtle" size="xs">
            {{ wsConnected ? 'WS Live' : 'Reconnecting...' }}
          </UBadge>
        </div>
        <div v-if="wfState" class="flex flex-wrap items-center gap-2 text-xs font-mono text-slate-500">
          <span>{{ wfState.analysis_mode }}</span>
          <span>&middot;</span>
          <span>{{ wfState.counts.fastqs }} FASTQs</span>
          <span>&middot;</span>
          <span>{{ wfState.counts.samples }} Samples</span>
          <span>&middot;</span>
          <span>{{ wfState.counts.patients }} Patients</span>
          <span>&middot;</span>
          <span>Retention: {{ wfState.retention_policy }}</span>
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
          v-else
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

    <!-- Live Visual-Linker Parallel/Sequential Workflow DAG -->
    <WorkflowLinkerGraph
      v-if="wfState"
      :nodes="wfState.nodes"
      :edges="wfState.edges"
      :selected-id="selectedStageId"
      @select="onNodeSelect"
    />

    <!-- ECharts Clinical Genomics Telemetry & Results Bento Grid -->
    <ClientOnly>
      <ResultStatsGrid
        v-if="projectStats"
        :stats="projectStats"
      />
    </ClientOnly>

    <!-- GitHub Actions-Style Drill-Down: Stage Outputs + Live Console Logs -->
    <div v-if="selectedNode" class="grid grid-cols-1 lg:grid-cols-12 gap-5">
      <!-- Left: Sub-items & Unlocked Files -->
      <UCard class="lg:col-span-5">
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
                @click="onNodeSelect(selectedNode.id); previewInPanel(f)"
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

      <!-- Right: GitHub Actions Live Console Log -->
      <UCard class="lg:col-span-7">
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="font-semibold text-sm">Live Console Log</span>
              <div class="inline-flex rounded-md border border-slate-200 dark:border-slate-700 p-0.5">
                <UButton
                  size="xs"
                  :variant="logScope === 'stage' ? 'solid' : 'ghost'"
                  :color="logScope === 'stage' ? 'primary' : 'neutral'"
                  @click="logScope = 'stage'"
                >
                  {{ selectedNode.label }}
                </UButton>
                <UButton
                  size="xs"
                  :variant="logScope === 'all' ? 'solid' : 'ghost'"
                  :color="logScope === 'all' ? 'primary' : 'neutral'"
                  @click="logScope = 'all'"
                >
                  All Logs
                </UButton>
              </div>
            </div>
            <UButton size="xs" variant="ghost" color="neutral" @click="autoScroll = !autoScroll">
              Auto-scroll: {{ autoScroll ? 'On' : 'Off' }}
            </UButton>
          </div>
        </template>

        <div
          ref="logBox"
          class="h-[420px] overflow-y-auto rounded-lg bg-slate-950 text-slate-100 p-3.5 font-mono text-xs leading-relaxed"
        >
          <div v-if="!logLines.length" class="text-slate-500">Waiting for log output...</div>
          <div v-for="(line, i) in logLines" :key="i" class="whitespace-pre-wrap break-all">
            <span class="select-none text-slate-600 mr-3">{{ String(i + 1).padStart(4, ' ') }}</span>{{ line }}
          </div>
        </div>
      </UCard>
    </div>

    <!-- Side Panel for Node Outputs (Teleport to body for overlay) -->
    <Teleport to="body">
      <div v-if="sidePanelOpen" class="fixed inset-0 z-50" @click.self="closeSidePanel">
        <!-- Backdrop -->
        <div class="absolute inset-0 bg-slate-950/30 backdrop-blur-md" />
        <!-- Panel -->
        <div class="absolute right-0 top-0 h-full w-[60vw] max-w-[60vw] bg-white dark:bg-slate-950 shadow-2xl flex flex-col">
          <!-- Header -->
          <div class="flex items-center justify-between px-4 py-3 border-b border-slate-200 dark:border-slate-800">
            <div class="flex items-center gap-3">
              <UIcon :name="sidePanelFileKind === 'table' ? 'i-lucide-table' : sidePanelFileKind === 'fastq' ? 'i-lucide-file-text' : sidePanelFileKind === 'bam' ? 'i-lucide-file-code' : sidePanelFileKind === 'html' ? 'i-lucide-file-code-2' : 'i-lucide-file'" class="h-5 w-5 text-indigo-500" />
              <div>
                <div class="font-semibold text-slate-900 dark:text-white truncate">{{ selectedNode?.label || 'Outputs' }}</div>
                <div class="text-xs text-slate-500 font-mono">{{ sidePanelFiles?.length || 0 }} files</div>
              </div>
            </div>
            <UButton size="xs" variant="ghost" color="neutral" icon="i-lucide-x" @click="closeSidePanel" class="btn-press-bounce" />
          </div>

          <!-- Content -->
          <div class="flex-1 overflow-hidden flex flex-col">
            <!-- File List -->
            <div class="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-1.5">
              <div v-if="sidePanelFolderError" class="text-xs text-amber-600 dark:text-amber-400 p-2 rounded bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800">
                {{ sidePanelFolderError }}
              </div>
              <div v-if="sidePanelTableLoading" class="text-xs text-slate-500 text-center py-4">Loading table preview...</div>
              <button
                v-for="f in sidePanelFiles"
                :key="f"
                type="button"
                class="w-full flex items-center justify-between gap-2 rounded-[12px] border border-slate-200/85 dark:border-slate-800 px-3 py-2 text-left text-xs font-mono hover:border-indigo-400 hover:bg-indigo-50/45 dark:hover:bg-indigo-950/30 transition cursor-pointer"
                @click="previewInPanel(f)"
              >
                <span class="truncate text-slate-800 dark:text-slate-100">{{ f }}</span>
                <UBadge :color="getFileKind(f) === 'table' ? 'primary' : getFileKind(f) === 'fastq' ? 'success' : getFileKind(f) === 'bam' ? 'info' : getFileKind(f) === 'html' ? 'purple' : 'neutral'" variant="soft" size="xs">{{ getFileKind(f).toUpperCase() }}</UBadge>
              </button>
              <div v-if="!sidePanelFiles?.length && !sidePanelFolderError" class="text-xs text-slate-500 py-4 text-center">No files found</div>
            </div>

            <!-- Preview Area -->
            <div v-if="sidePanelPreviewPath" class="border-t border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/50">
              <div class="flex items-center justify-between px-3 py-2 border-b border-slate-200 dark:border-slate-800">
                <div class="flex items-center gap-2 text-xs">
                  <UIcon :name="sidePanelFileKind === 'table' ? 'i-lucide-table' : sidePanelFileKind === 'fastq' ? 'i-lucide-file-text' : sidePanelFileKind === 'bam' ? 'i-lucide-file-code' : sidePanelFileKind === 'html' ? 'i-lucide-file-code-2' : 'i-lucide-file'" class="h-4 w-4 text-slate-500" />
                  <span class="font-mono text-slate-700 dark:text-slate-300 truncate max-w-[200px]">{{ sidePanelPreviewPath }}</span>
                </div>
                <div class="flex items-center gap-1.5">
                  <UButton v-if="isDesktopApp" size="xs" variant="outline" color="neutral" icon="i-lucide-folder-open" @click="openSidePanelFolder" class="h-7 px-2 btn-press-bounce" />
                  <UButton size="xs" variant="ghost" color="neutral" icon="i-lucide-x" @click="sidePanelPreviewPath = null" class="h-7 px-2 btn-press-bounce" />
                </div>
              </div>
              <div class="p-3 overflow-auto flex-1 min-h-[200px] max-h-[400px]">
                <!-- FASTQ Preview -->
                <FastqViewer v-if="sidePanelFileKind === 'fastq'" :project-id="projectId" :project-dir="project?.project?.directory || project?.directory" :path="sidePanelPreviewPath" :lines="100" />
                <!-- BAM Preview -->
                <BamViewer v-if="sidePanelFileKind === 'bam'" :project-id="projectId" :project-dir="project?.project?.directory || project?.directory" :path="sidePanelPreviewPath" :lines="100" />
                <!-- Table Preview -->
                <div v-if="sidePanelFileKind === 'table'">
                  <div v-if="sidePanelTableLoading" class="flex items-center justify-center h-64 text-slate-500">Loading...</div>
                  <div v-else-if="sidePanelTableCols.length && sidePanelTableRows.length" class="overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
                    <table class="w-full text-xs font-mono">
                      <thead class="sticky top-0 bg-slate-100 dark:bg-slate-800">
                        <tr>
                          <th v-for="col in sidePanelTableCols" :key="col" class="px-2 py-1 text-left font-semibold text-slate-700 dark:text-slate-300 border-b border-slate-200 dark:border-slate-700">{{ col }}</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="(row, ri) in sidePanelTableRows" :key="ri" :class="ri % 2 === 0 ? 'bg-white dark:bg-slate-950' : 'bg-slate-50 dark:bg-slate-900'">
                          <td v-for="(cell, ci) in row" :key="ci" class="px-2 py-1 border-b border-slate-100 dark:border-slate-800 text-slate-800 dark:text-slate-200">{{ cell }}</td>
                        </tr>
                      </tbody>
                    </table>
                    <div class="px-3 py-2 text-xs text-slate-500 border-t border-slate-200 dark:border-slate-700">
                      Showing {{ sidePanelTableRows.length }} of {{ sidePanelTableQuery?.total_rows || sidePanelTableRows.length }} rows
                    </div>
                  </div>
                  <div v-else class="text-slate-500 text-center py-8">No data to preview</div>
                </div>
                <!-- HTML/PDF Preview -->
                <iframe v-if="sidePanelFileKind === 'html'" :src="sidePanelFileUrl" class="w-full h-full min-h-[400px] border-0 rounded-lg" />
                <div v-if="sidePanelFileKind === 'pdf'" class="flex items-center justify-center h-64 text-slate-500">
                  <div class="text-center">
                    <UIcon name="i-lucide-file-type" class="h-12 w-12 mx-auto mb-2 text-slate-400" />
                    <p>PDF preview not available inline.</p>
                    <UButton size="sm" color="primary" class="mt-2 btn-press-bounce" @click="window.open(sidePanelFileUrl, '_blank')">Open in New Tab</UButton>
                  </div>
                </div>
                <!-- Other files -->
                <div v-if="!['fastq','bam','table','html','pdf'].includes(sidePanelFileKind)" class="flex items-center justify-center h-64 text-slate-500">
                  <div class="text-center">
                    <UIcon name="i-lucide-file" class="h-12 w-12 mx-auto mb-2 text-slate-400" />
                    <p>Preview not available for this file type.</p>
                    <UButton size="sm" color="primary" class="mt-2 btn-press-bounce" @click="window.open(sidePanelFileUrl, '_blank')">Download / Open</UButton>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
