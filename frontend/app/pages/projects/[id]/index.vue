<script setup lang="ts">
import type { DagEdge, DagNode } from '~/components/WorkflowLinkerGraph.vue'
import type { ProjectStats } from '~/components/ResultStatsGrid.vue'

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

const project = ref<{ id: number; name: string; status: string; analysis_mode: string; error_message?: string } | null>(null)
const wfState = ref<WorkflowState | null>(null)
const projectStats = ref<ProjectStats | null>(null)
const selectedStageId = ref<string>('fastqc')
const logScope = ref<'stage' | 'all'>('all')
const logLines = ref<string[]>([])
const autoScroll = ref(true)
const logBox = ref<HTMLElement | null>(null)

const previewOpen = ref(false)
const previewPath = ref<string | null>(null)
const busyAction = ref(false)

const wsConnected = ref(false)
let ws: WebSocket | null = null
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
let destroyed = false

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
  // Behind parent Nginx (/oraraksha/api), connect WS over same host; on direct :8088, connect to API port
  const wsUrl = base.startsWith('/oraraksha')
    ? `${proto}//${window.location.host}${base}/projects/${projectId.value}/ws`
    : `${String(config.public.wsOrigin || 'ws://127.0.0.1:8089').replace(/\/+$/, '')}/api/projects/${projectId.value}/ws`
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

function openPreview(path: string) {
  previewPath.value = path
  previewOpen.value = true
}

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
          class="h-9 px-3.5 rounded-[10px] text-[13px]"
          :loading="busyAction"
          @click="stopRun"
        >
          Stop Run
        </UButton>
        <UButton
          v-else
          size="sm"
          icon="i-lucide-rotate-cw"
          class="h-9 px-3.5 rounded-[10px] text-[13px] btn-primary-pro"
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
          class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro"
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
      @select="(id) => { selectedStageId = id }"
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
                @click="openPreview(f)"
              >
                <span class="truncate text-slate-800 dark:text-slate-100">{{ f }}</span>
                <UBadge color="primary" variant="soft" size="xs">View</UBadge>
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

    <!-- 42basepairs-Style File Preview Modal -->
    <FilePreviewModal
      v-model:open="previewOpen"
      :project-id="projectId"
      :path="previewPath"
    />
  </div>
</template>
