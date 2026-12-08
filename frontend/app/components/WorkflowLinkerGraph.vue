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

const nodeById = computed(() => {
  const m = new Map<string, DagNode>()
  for (const n of props.nodes) m.set(n.id, n)
  return m
})

const vlConnections = computed<ConnectionDescriptor[]>(() =>
  props.edges.map((e) => {
    const src = nodeById.value.get(e.from)
    const dst = nodeById.value.get(e.to)
    let stroke = '#94a3b8'
    let dashArray: string | undefined
    if (dst?.status === 'failed' || src?.status === 'failed') {
      stroke = '#f43f5e'
    } else if (dst?.status === 'running') {
      stroke = '#0ea5e9'
      dashArray = '6 4'
    } else if (dst?.status === 'completed' || (src?.status === 'completed' && props.previewMode)) {
      stroke = '#10b981'
    } else if (src?.status === 'completed') {
      stroke = '#14b8a6'
    }
    return {
      id: `${e.from}->${e.to}`,
      from: { blockId: e.from },
      to: { blockId: e.to },
      style: {
        stroke,
        strokeWidth: dst?.status === 'running' ? 2.5 : 2,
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
      collision: { gap: 12 },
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

function statusBadgeColor(status?: string): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  if (status === 'running') return 'info'
  if (status === 'completed') return 'success'
  if (status === 'failed') return 'error'
  return 'neutral'
}

function cardBorderClass(node: DagNode): string {
  const isSel = props.selectedId === node.id
  if (isSel) return 'ring-2 ring-teal-500 border-teal-500'
  if (node.status === 'running') return 'border-sky-400 dark:border-sky-500 shadow-sm shadow-sky-500/15'
  if (node.status === 'completed') return 'border-emerald-400/80 dark:border-emerald-600/80'
  if (node.status === 'failed') return 'border-rose-400 dark:border-rose-500'
  return 'border-slate-200 dark:border-slate-800'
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
  <div class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-5 overflow-x-auto">
    <div class="flex flex-wrap items-center justify-between gap-2 mb-4">
      <div class="flex items-center gap-2 text-xs font-medium text-slate-500 dark:text-slate-400">
        <span class="inline-flex items-center gap-1.5">
          <span class="h-2 w-2 rounded-full bg-teal-500" />
          Parallel &amp; Sequential DAG
        </span>
        <span>&middot;</span>
        <span>Drag cards to rearrange &middot; Click any card to inspect logs &amp; files</span>
      </div>
      <div class="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
        <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-slate-400" /> Queued</span>
        <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-sky-500 animate-pulse" /> Processing</span>
        <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-emerald-500" /> Done</span>
        <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-full bg-rose-500" /> Failed</span>
      </div>
    </div>

    <ClientOnly>
      <VisualLinker
        :connections="vlConnections"
        :config="vlConfig"
        class="relative min-w-[980px] min-h-[300px] py-2"
      >
        <div class="grid grid-cols-6 gap-x-8 gap-y-5 items-center relative z-10" @pointerdown.capture="onPointerDown">
          <!-- Column 0: Inputs -->
          <div class="flex flex-col justify-center">
            <button
              v-if="pick('inputs')"
              type="button"
              :data-vl-block="'inputs'"
              class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
              :class="cardBorderClass(pick('inputs')!)"
              @pointerup="onCardPointerUp('inputs', $event)"
              @dblclick="emit('select', 'inputs')"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-mono uppercase tracking-wider text-slate-400">Input</span>
                <UBadge :color="statusBadgeColor(pick('inputs')!.status)" variant="subtle" size="xs">
                  {{ pick('inputs')!.total_items }} FASTQs
                </UBadge>
              </div>
              <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick('inputs')!.label }}</div>
              <div class="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{{ pick('inputs')!.tool }}</div>
            </button>
          </div>

          <!-- Column 1: Parallel Fork (FastQC || Trimmomatic) -->
          <div class="flex flex-col gap-5">
            <template v-for="nid in ['fastqc', 'trimming']" :key="nid">
              <button
                v-if="pick(nid)"
                type="button"
                :data-vl-block="nid"
                class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
                :class="cardBorderClass(pick(nid)!)"
                @pointerup="onCardPointerUp(nid, $event)"
                @dblclick="emit('select', nid)"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <span class="text-[11px] font-mono text-slate-400">{{ nid === 'fastqc' ? 'QC Lane' : 'Main Lane' }}</span>
                  <UBadge :color="statusBadgeColor(pick(nid)!.status)" variant="subtle" size="xs">
                    {{ pick(nid)!.status || 'ready' }}
                  </UBadge>
                </div>
                <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick(nid)!.label }}</div>
                <div class="mt-2 flex items-center justify-between text-xs font-mono">
                  <span class="text-slate-600 dark:text-slate-300">
                    {{ pick(nid)!.processed_count ?? 0 }}/{{ pick(nid)!.total_items }} {{ pick(nid)!.item_unit }}
                  </span>
                  <span v-if="(pick(nid)!.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400 font-semibold">
                    {{ pick(nid)!.processing_count }} active
                  </span>
                </div>
                <div class="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="pick(nid)!.status === 'failed' ? 'bg-rose-500' : pick(nid)!.status === 'running' ? 'bg-sky-500' : 'bg-emerald-500'"
                    :style="{ width: `${progressPct(pick(nid)!)}%` }"
                  />
                </div>
              </button>
            </template>
          </div>

          <!-- Column 2: MultiQC || BWA-MEM -->
          <div class="flex flex-col gap-5">
            <template v-for="nid in ['multiqc', 'alignment']" :key="nid">
              <button
                v-if="pick(nid)"
                type="button"
                :data-vl-block="nid"
                class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
                :class="cardBorderClass(pick(nid)!)"
                @pointerup="onCardPointerUp(nid, $event)"
                @dblclick="emit('select', nid)"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <span class="text-[11px] font-mono text-slate-400">{{ pick(nid)!.tool }}</span>
                  <UBadge :color="statusBadgeColor(pick(nid)!.status)" variant="subtle" size="xs">
                    {{ pick(nid)!.status || 'ready' }}
                  </UBadge>
                </div>
                <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick(nid)!.label }}</div>
                <div class="mt-2 flex items-center justify-between text-xs font-mono">
                  <span class="text-slate-600 dark:text-slate-300">
                    {{ pick(nid)!.processed_count ?? 0 }}/{{ pick(nid)!.total_items }} {{ pick(nid)!.item_unit }}
                  </span>
                  <span v-if="(pick(nid)!.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400 font-semibold">
                    {{ pick(nid)!.processing_count }} active
                  </span>
                </div>
                <div class="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="pick(nid)!.status === 'failed' ? 'bg-rose-500' : pick(nid)!.status === 'running' ? 'bg-sky-500' : 'bg-emerald-500'"
                    :style="{ width: `${progressPct(pick(nid)!)}%` }"
                  />
                </div>
              </button>
            </template>
          </div>

          <!-- Column 3: Parallel Fork (MapInsights QC || Variant Calling) -->
          <div class="flex flex-col gap-5">
            <template v-for="nid in ['qc', 'calling']" :key="nid">
              <button
                v-if="pick(nid)"
                type="button"
                :data-vl-block="nid"
                class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
                :class="cardBorderClass(pick(nid)!)"
                @pointerup="onCardPointerUp(nid, $event)"
                @dblclick="emit('select', nid)"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <span class="text-[11px] font-mono text-slate-400">{{ pick(nid)!.tool }}</span>
                  <UBadge :color="statusBadgeColor(pick(nid)!.status)" variant="subtle" size="xs">
                    {{ pick(nid)!.status || 'ready' }}
                  </UBadge>
                </div>
                <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick(nid)!.label }}</div>
                <div class="mt-2 flex items-center justify-between text-xs font-mono">
                  <span class="text-slate-600 dark:text-slate-300">
                    {{ pick(nid)!.processed_count ?? 0 }}/{{ pick(nid)!.total_items }} {{ pick(nid)!.item_unit }}
                  </span>
                  <span v-if="(pick(nid)!.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400 font-semibold">
                    {{ pick(nid)!.processing_count }} active
                  </span>
                </div>
                <div class="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="pick(nid)!.status === 'failed' ? 'bg-rose-500' : pick(nid)!.status === 'running' ? 'bg-sky-500' : 'bg-emerald-500'"
                    :style="{ width: `${progressPct(pick(nid)!)}%` }"
                  />
                </div>
              </button>
            </template>
          </div>

          <!-- Column 4: ANNOVAR + Filter -->
          <div class="flex flex-col justify-center">
            <button
              v-if="pick('annotation')"
              type="button"
              :data-vl-block="'annotation'"
              class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
              :class="cardBorderClass(pick('annotation')!)"
              @pointerup="onCardPointerUp('annotation', $event)"
              @dblclick="emit('select', 'annotation')"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="text-[11px] font-mono text-slate-400">{{ pick('annotation')!.tool }}</span>
                <UBadge :color="statusBadgeColor(pick('annotation')!.status)" variant="subtle" size="xs">
                  {{ pick('annotation')!.status || 'ready' }}
                </UBadge>
              </div>
              <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick('annotation')!.label }}</div>
              <div class="mt-2 flex items-center justify-between text-xs font-mono">
                <span class="text-slate-600 dark:text-slate-300">
                  {{ pick('annotation')!.processed_count ?? 0 }}/{{ pick('annotation')!.total_items }} {{ pick('annotation')!.item_unit }}
                </span>
                <span v-if="(pick('annotation')!.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400 font-semibold">
                  {{ pick('annotation')!.processing_count }} active
                </span>
              </div>
              <div class="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div
                  class="h-full rounded-full transition-all duration-300"
                  :class="pick('annotation')!.status === 'failed' ? 'bg-rose-500' : pick('annotation')!.status === 'running' ? 'bg-sky-500' : 'bg-emerald-500'"
                  :style="{ width: `${progressPct(pick('annotation')!)}%` }"
                />
              </div>
            </button>
          </div>

          <!-- Column 5: Join -> Patient PDF Report -->
          <div class="flex flex-col justify-center">
            <button
              v-if="pick('report')"
              type="button"
              :data-vl-block="'report'"
              class="text-left rounded-xl border bg-white dark:bg-slate-900 p-3.5 transition hover:border-teal-400 cursor-grab active:cursor-grabbing select-none"
              :class="cardBorderClass(pick('report')!)"
              @pointerup="onCardPointerUp('report', $event)"
              @dblclick="emit('select', 'report')"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="text-[11px] font-mono text-slate-400">Final Output</span>
                <UBadge :color="statusBadgeColor(pick('report')!.status)" variant="subtle" size="xs">
                  {{ pick('report')!.status || 'ready' }}
                </UBadge>
              </div>
              <div class="mt-1 font-semibold text-sm text-slate-900 dark:text-white">{{ pick('report')!.label }}</div>
              <div class="mt-2 flex items-center justify-between text-xs font-mono">
                <span class="text-slate-600 dark:text-slate-300">
                  {{ pick('report')!.processed_count ?? 0 }}/{{ pick('report')!.total_items }} {{ pick('report')!.item_unit }}
                </span>
                <span v-if="(pick('report')!.processing_count || 0) > 0" class="text-sky-600 dark:text-sky-400 font-semibold">
                  {{ pick('report')!.processing_count }} active
                </span>
              </div>
              <div class="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div
                  class="h-full rounded-full transition-all duration-300"
                  :class="pick('report')!.status === 'failed' ? 'bg-rose-500' : pick('report')!.status === 'running' ? 'bg-sky-500' : 'bg-emerald-500'"
                  :style="{ width: `${progressPct(pick('report')!)}%` }"
                />
              </div>
            </button>
          </div>
        </div>
      </VisualLinker>
    </ClientOnly>
  </div>
</template>
