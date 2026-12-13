<script setup lang="ts">
import { VisualLinker } from '@macrulez/visual-linker-vue'
import type { ConnectionDescriptor } from '@macrulez/visual-linker-vue'

export interface DagNodeItem {
  id: string
  state: string
}

export interface DagNode {
  id: string
  stage: string
  label: string
  tool: string
  lane: string
  col: number
  item_unit: string
  total_items: number
  expected_outputs?: string[]
  status?: 'queued' | 'running' | 'completed' | 'failed'
  processing_count?: number
  processed_count?: number
  failed_count?: number
  started_at?: string | null
  finished_at?: string | null
  items?: DagNodeItem[]
  outputs?: string[]
}

export interface DagEdge {
  from: string
  to: string
}

const props = defineProps<{
  nodes: DagNode[]
  edges: DagEdge[]
  selectedId?: string | null
  previewMode?: boolean
}>()

const emit = defineEmits<{
  (e: 'select', id: string): void
}>()

const columns: Array<{ ids: string[]; centered?: boolean }> = [
  { ids: ['inputs'], centered: true },
  { ids: ['fastqc', 'trimming'] },
  { ids: ['multiqc', 'alignment'] },
  { ids: ['qc', 'calling'] },
  { ids: ['annotation'], centered: true },
  { ids: ['report'], centered: true },
]

const nodeById = computed(() => {
  const m = new Map<string, DagNode>()
  for (const n of props.nodes) m.set(n.id, n)
  return m
})

const inDegree = computed(() => {
  const m = new Map<string, number>()
  for (const e of props.edges) m.set(e.to, (m.get(e.to) || 0) + 1)
  return m
})

const outDegree = computed(() => {
  const m = new Map<string, number>()
  for (const e of props.edges) m.set(e.from, (m.get(e.from) || 0) + 1)
  return m
})

const statusCounts = computed(() => ({
  queued: props.nodes.filter((node) => !node.status || node.status === 'queued').length,
  running: props.nodes.filter((node) => node.status === 'running').length,
  completed: props.nodes.filter((node) => node.status === 'completed').length,
  failed: props.nodes.filter((node) => node.status === 'failed').length,
}))

const vlConnections = computed<ConnectionDescriptor[]>(() =>
  props.edges.map((e) => {
    const src = nodeById.value.get(e.from)
    const dst = nodeById.value.get(e.to)
    let stroke = '#a5b4fc'
    let dashArray: string | undefined
    if (dst?.status === 'failed' || src?.status === 'failed') {
      stroke = '#fb7185'
    } else if (dst?.status === 'running') {
      stroke = '#f59e0b'
      dashArray = '6 4'
    } else if (dst?.status === 'completed' || (src?.status === 'completed' && props.previewMode)) {
      stroke = '#34d399'
    } else if (src?.status === 'completed') {
      stroke = '#38bdf8'
    }
    return {
      id: `${e.from}->${e.to}`,
      from: { blockId: e.from, portId: 'out' },
      to: { blockId: e.to, portId: 'in' },
      style: {
        stroke,
        strokeWidth: dst?.status === 'running' ? 2.75 : 2,
        dashArray,
      },
    }
  }),
)

const vlConfig = {
  blocks: {
    draggable: true,
    drag: {
      bounds: 'container' as const,
      collision: { gap: 14 },
    },
  },
  lines: {
    curve: 'bezier' as const,
  },
  markers: {
    end: { shape: 'arrow' as const },
  },
}

let downX = 0
let downY = 0
function onPointerDown(ev: PointerEvent) {
  downX = ev.clientX
  downY = ev.clientY
}
function onCardPointerUp(id: string, ev: PointerEvent) {
  if (Math.hypot(ev.clientX - downX, ev.clientY - downY) < 6) {
    emit('select', id)
  }
}

function topBarClass(status?: string): string {
  if (status === 'running') return 'bg-gradient-to-r from-amber-300 via-amber-400 to-sky-400 animate-pulse'
  if (status === 'completed') return 'bg-gradient-to-r from-emerald-300 to-teal-400'
  if (status === 'failed') return 'bg-rose-400'
  return 'bg-indigo-200 dark:bg-indigo-900'
}

function cardSurfaceClass(node: DagNode): string {
  const isSel = props.selectedId === node.id
  if (node.status === 'running') {
    return isSel
      ? 'border-amber-400 ring-4 ring-amber-400/25 bg-amber-50/70 dark:bg-amber-950/30 shadow-md'
      : 'border-amber-300 dark:border-amber-500/80 ring-4 ring-amber-300/20 bg-amber-50/45 dark:bg-amber-950/20 shadow-sm'
  }
  if (node.status === 'failed') {
    return isSel
      ? 'border-rose-400 ring-4 ring-rose-400/25 bg-rose-50/70 dark:bg-rose-950/30 shadow-md'
      : 'border-rose-300 dark:border-rose-500/80 ring-2 ring-rose-400/15 bg-rose-50/40 dark:bg-rose-950/20'
  }
  if (node.status === 'completed') {
    return isSel
      ? 'border-indigo-500 ring-4 ring-indigo-500/20 bg-emerald-50/45 dark:bg-emerald-950/25 shadow-md'
      : 'border-emerald-200 dark:border-emerald-800/80 ring-2 ring-emerald-300/20 bg-white dark:bg-slate-900'
  }
  return isSel
    ? 'border-indigo-500 ring-4 ring-indigo-500/20 bg-white dark:bg-slate-900 shadow-md'
    : 'border-slate-200/90 dark:border-slate-700/90 ring-2 ring-indigo-100/70 dark:ring-slate-800/60 bg-white/95 dark:bg-slate-900/95'
}

function statusPillClass(status?: string): string {
  if (status === 'running') return 'bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200'
  if (status === 'completed') return 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200'
  if (status === 'failed') return 'bg-rose-100 text-rose-800 dark:bg-rose-900/60 dark:text-rose-200'
  return 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
}

function portDotClass(active: boolean, status?: string): string {
  if (!active) return 'border-2 border-indigo-200 dark:border-slate-600 bg-white dark:bg-slate-900'
  if (status === 'running') return 'bg-amber-400 ring-2 ring-amber-300/60'
  if (status === 'failed') return 'bg-rose-400'
  if (status === 'completed') return 'bg-emerald-400'
  return 'bg-indigo-500'
}

function progressPct(node: DagNode): number {
  const total = node.total_items || 0
  if (total <= 0) return 0
  return Math.min(100, Math.round(((node.processed_count || 0) / total) * 100))
}

function pick(id: string): DagNode | undefined {
  return nodeById.value.get(id)
}
</script>

<template>
  <div class="rounded-[22px] border border-slate-200/85 dark:border-slate-800 bg-figma-dots shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] overflow-hidden">
    <!-- Top Canvas Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-slate-200/75 dark:border-slate-800/80 bg-white dark:bg-slate-900">
      <div class="flex flex-wrap items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-300">
        <span class="inline-flex items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-100">
          <span class="h-2.5 w-2.5 rounded-full bg-indigo-500" />
          Pipeline Execution DAG
        </span>
        <span class="text-slate-300 dark:text-slate-700">&middot;</span>
        <span class="text-slate-500 dark:text-slate-400">
          {{ previewMode
            ? `Interactive pipeline flow · ${nodes.length} connected nodes across ${columns.length} stages`
            : 'Drag nodes to arrange · Click any node to inspect logs & outputs' }}
        </span>
      </div>
      <div class="flex flex-wrap items-center gap-3 text-xs font-medium text-slate-600 dark:text-slate-300">
        <span class="inline-flex items-center gap-1.5">
          <span class="h-2.5 w-2.5 rounded-full border-2 border-slate-400" /> Queued ({{ statusCounts.queued }})
        </span>
        <span class="inline-flex items-center gap-1.5 text-amber-700 dark:text-amber-300">
          <span class="relative inline-flex h-3.5 w-3.5 items-center justify-center">
            <svg class="gh-actions-ring h-3.5 w-3.5 text-amber-500" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity="0.25" stroke-width="2" />
              <path d="M14 8a6 6 0 0 0-6-6" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
            <span class="absolute h-1.5 w-1.5 rounded-full bg-amber-500" />
          </span>
          Running ({{ statusCounts.running }})
        </span>
        <span class="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-300">
          <span class="inline-flex h-3.5 w-3.5 items-center justify-center rounded-full bg-emerald-500 text-white">
            <UIcon name="i-lucide-check" class="h-2.5 w-2.5" />
          </span>
          Completed ({{ statusCounts.completed }})
        </span>
        <span class="inline-flex items-center gap-1.5 text-rose-700 dark:text-rose-300">
          <span class="inline-flex h-3.5 w-3.5 items-center justify-center rounded-full bg-rose-500 text-white">
            <UIcon name="i-lucide-x" class="h-2.5 w-2.5" />
          </span>
          Failed ({{ statusCounts.failed }})
        </span>
      </div>
    </div>

    <!-- Figma Dotted Canvas -->
    <div class="p-6 overflow-x-auto">
      <ClientOnly>
        <VisualLinker
          :connections="vlConnections"
          :config="vlConfig"
          class="relative min-w-[1060px] min-h-[340px] py-3"
        >
          <div class="grid grid-cols-6 gap-x-9 gap-y-6 items-center relative z-10" @pointerdown.capture="onPointerDown">
            <div
              v-for="(col, colIdx) in columns"
              :key="colIdx"
              class="flex flex-col"
              :class="col.centered ? 'justify-center' : 'gap-6'"
            >
              <template v-for="nid in col.ids" :key="nid">
                <button
                  v-if="pick(nid)"
                  type="button"
                  :data-vl-block="nid"
                  class="group relative text-left rounded-[20px] border-2 px-4 pt-3 pb-3.5 transition-all cursor-grab active:cursor-grabbing select-none"
                  :class="cardSurfaceClass(pick(nid)!)"
                  @pointerup="onCardPointerUp(nid, $event)"
                  @dblclick="emit('select', nid)"
                >
                  <!-- Left Input Port Node (exact VisualLinker port anchor) -->
                  <span
                    v-if="(inDegree.get(nid) || 0) > 0"
                    data-vl-port="in"
                    data-vl-side="left"
                    class="pointer-events-none absolute -left-2.5 top-1/2 -translate-y-1/2 flex h-5 w-5 items-center justify-center rounded-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 shadow-xs"
                  >
                    <span
                      class="h-2.5 w-2.5 rounded-full"
                      :class="portDotClass(pick(nid)!.status !== 'queued', pick(nid)!.status)"
                    />
                  </span>

                  <!-- Right Output Port Node (exact VisualLinker port anchor) -->
                  <span
                    v-if="(outDegree.get(nid) || 0) > 0"
                    data-vl-port="out"
                    data-vl-side="right"
                    class="pointer-events-none absolute -right-2.5 top-1/2 -translate-y-1/2 flex h-5 w-5 items-center justify-center rounded-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 shadow-xs"
                  >
                    <span
                      class="h-2.5 w-2.5 rounded-full"
                      :class="portDotClass(pick(nid)!.status === 'completed' || pick(nid)!.status === 'running', pick(nid)!.status)"
                    />
                  </span>

                  <!-- Top Colored Pill Accent Bar (Image 3) -->
                  <div class="h-1.5 w-full rounded-full mb-2.5" :class="topBarClass(pick(nid)!.status)" />

                  <!-- Title Row + GitHub Actions Status Indicator -->
                  <div class="flex items-start justify-between gap-2">
                    <div class="min-w-0">
                      <div class="font-bold text-[13px] leading-snug text-slate-900 dark:text-white truncate">
                        {{ pick(nid)!.label }}
                      </div>
                      <div class="text-[11px] font-mono text-slate-500 dark:text-slate-400 truncate mt-0.5">
                        {{ pick(nid)!.tool }}
                      </div>
                    </div>

                    <!-- GitHub Actions Style Status Icon -->
                    <span class="shrink-0 mt-0.5" :title="pick(nid)!.status || 'queued'">
                      <!-- Running: GitHub Actions yellow spinning ring + center dot -->
                      <span
                        v-if="pick(nid)!.status === 'running'"
                        class="relative inline-flex h-5 w-5 items-center justify-center"
                      >
                        <svg class="gh-actions-ring h-5 w-5 text-amber-500" viewBox="0 0 20 20" fill="none">
                          <circle cx="10" cy="10" r="7.5" stroke="currentColor" stroke-opacity="0.25" stroke-width="2.2" />
                          <path d="M17.5 10a7.5 7.5 0 0 0-7.5-7.5" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
                        </svg>
                        <span class="absolute h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
                      </span>
                      <!-- Completed -->
                      <span
                        v-else-if="pick(nid)!.status === 'completed'"
                        class="inline-flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 text-white shadow-xs"
                      >
                        <UIcon name="i-lucide-check" class="h-3 w-3" />
                      </span>
                      <!-- Failed -->
                      <span
                        v-else-if="pick(nid)!.status === 'failed'"
                        class="inline-flex h-5 w-5 items-center justify-center rounded-full bg-rose-500 text-white shadow-xs"
                      >
                        <UIcon name="i-lucide-x" class="h-3 w-3" />
                      </span>
                      <!-- Queued / Ready -->
                      <span
                        v-else
                        class="inline-flex h-5 w-5 items-center justify-center rounded-full border-2 border-slate-300 dark:border-slate-600 text-slate-400"
                      >
                        <span class="h-1.5 w-1.5 rounded-full bg-slate-300 dark:bg-slate-600" />
                      </span>
                    </span>
                  </div>

                  <!-- Input / Output Semantic Rows (Image 3 layout) -->
                  <div class="mt-2.5 flex items-center justify-between text-[11px] font-mono">
                    <span class="text-slate-500 dark:text-slate-400">
                      {{ pick(nid)!.processed_count ?? 0 }}/{{ pick(nid)!.total_items }} {{ pick(nid)!.item_unit }}
                    </span>
                    <span
                      class="rounded-full px-1.5 py-0.5 text-[10px] font-semibold capitalize"
                      :class="statusPillClass(pick(nid)!.status)"
                    >
                      {{ pick(nid)!.status === 'running' && (pick(nid)!.processing_count || 0) > 0
                        ? `${pick(nid)!.processing_count} running`
                        : (pick(nid)!.status || 'queued') }}
                    </span>
                  </div>

                  <!-- Progress Bar -->
                  <div class="mt-2 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      class="h-full rounded-full transition-all duration-300"
                      :class="pick(nid)!.status === 'failed'
                        ? 'bg-rose-500'
                        : pick(nid)!.status === 'running'
                          ? 'bg-amber-500'
                          : pick(nid)!.status === 'completed'
                            ? 'bg-emerald-500'
                            : 'bg-slate-300 dark:bg-slate-700'"
                      :style="{ width: `${pick(nid)!.status === 'running' ? Math.max(progressPct(pick(nid)!), 14) : progressPct(pick(nid)!)}%` }"
                    />
                  </div>
                </button>
              </template>
            </div>
          </div>
        </VisualLinker>
      </ClientOnly>
    </div>
  </div>
</template>
