<script setup lang="ts">
import type { JobEventItem } from '~/composables/useJobStream'

const props = defineProps<{
  projectId: number
  status: string
  currentStage: string | null
  progressPct: number
  errorMessage: string | null
  events: JobEventItem[]
  sseConnected: boolean
  logLines: string[]
}>()

const emit = defineEmits<{
  (e: 'start', mode: 'fresh' | 'resume'): void
  (e: 'stop'): void
  (e: 'refresh'): void
}>()

const logFilter = ref<'all' | 'issues'>('all')

const STAGES = [
  { key: 'fastqc', num: '01', label: 'FastQC' },
  { key: 'multiqc', num: '02', label: 'MultiQC' },
  { key: 'trimming', num: '03', label: 'Trimmomatic' },
  { key: 'alignment', num: '04', label: 'BWA-MEM' },
  { key: 'qc', num: '05', label: 'MapInsights' },
  { key: 'calling', num: '06', label: 'Calling' },
  { key: 'annotation', num: '07', label: 'ANNOVAR + PDF' },
]

const isBusy = computed(() => ['queued', 'running', 'stopping'].includes(props.status))

function stageState(stageKey: string) {
  if (props.status === 'finished') return 'done'
  const idx = STAGES.findIndex((s) => s.key === stageKey)
  const curIdx = STAGES.findIndex((s) => s.key === props.currentStage)
  if (curIdx < 0) return ''
  if (idx < curIdx) return 'done'
  if (idx === curIdx) return props.status === 'error' ? 'error' : props.status === 'running' ? 'active' : ''
  return ''
}

const sampleMatrix = computed(() => {
  const map = new Map<string, Record<string, string>>()
  for (const ev of props.events) {
    if (!ev.sample_id || ev.sample_id === 'project') continue
    if (!map.has(ev.sample_id)) map.set(ev.sample_id, {})
    const rec = map.get(ev.sample_id)!
    rec[ev.stage] = ev.state
  }
  return Array.from(map.entries()).map(([sample, stages]) => ({ sample, stages }))
})

const filteredLog = computed(() => {
  if (logFilter.value === 'all') return props.logLines
  return props.logLines.filter((l) => /error|warn|fail|exception/i.test(l))
})
</script>

<template>
  <div>
    <div v-if="errorMessage" class="banner banner-danger" role="alert">
      <SolarIcon name="danger-triangle-linear" :size="18" />
      <span>{{ errorMessage }}</span>
    </div>

    <!-- Run Telemetry & Controls -->
    <div class="panel" style="margin-bottom: 1.25rem;">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 1rem;">
        <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
          <span
            class="pill"
            :class="status === 'finished' ? 'pill-success' : status === 'error' ? 'pill-danger' : 'pill-warn'"
          >
            {{ status }} &middot; {{ progressPct }}%
          </span>
          <span v-if="sseConnected" class="pill pill-teal">
            <SolarIcon name="pulse-2-linear" :size="13" />
            <span>SSE Connected</span>
          </span>
        </div>

        <div style="display: flex; gap: 0.5rem; flex-wrap: wrap;">
          <button type="button" class="btn btn-teal btn-sm" :disabled="isBusy" @click="emit('start', 'fresh')">
            <SolarIcon name="play-linear" :size="15" />
            <span>Start Fresh</span>
          </button>
          <button
            v-if="status === 'stopped' || status === 'error'"
            type="button"
            class="btn btn-primary btn-sm"
            :disabled="isBusy"
            @click="emit('start', 'resume')"
          >
            <SolarIcon name="restart-linear" :size="15" />
            <span>Resume Snakemake</span>
          </button>
          <button
            v-if="status === 'running' || status === 'queued'"
            type="button"
            class="btn btn-danger btn-sm"
            @click="emit('stop')"
          >
            <SolarIcon name="stop-circle-linear" :size="15" />
            <span>Stop Run</span>
          </button>
        </div>
      </div>

      <div class="dag-rail">
        <div v-for="s in STAGES" :key="s.key" class="dag-node" :class="stageState(s.key)">
          <span class="tabular" style="font-size: 0.72rem; opacity: 0.8;">{{ s.num }}</span>
          <strong style="font-size: 0.82rem;">{{ s.label }}</strong>
        </div>
      </div>
      <div class="progress-track" style="margin-top: 0.85rem;">
        <div class="progress-fill" :style="{ width: `${progressPct}%` }" />
      </div>
    </div>

    <!-- Sample x Stage Matrix -->
    <div v-if="sampleMatrix.length" class="panel" style="margin-bottom: 1.25rem;">
      <div class="section-kicker">Per-Sample DAG Matrix</div>
      <h2 style="margin: 0 0 0.75rem; font-size: 1.02rem;">Sample Rule Progress</h2>
      <div style="overflow-x: auto;">
        <table class="data-table">
          <thead>
            <tr>
              <th>Sample / Pair</th>
              <th v-for="s in STAGES" :key="s.key">{{ s.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in sampleMatrix" :key="row.sample">
              <td class="tabular"><strong>{{ row.sample }}</strong></td>
              <td v-for="s in STAGES" :key="s.key">
                <span
                  v-if="row.stages[s.key]"
                  class="pill"
                  :class="row.stages[s.key] === 'completed' ? 'pill-success' : row.stages[s.key] === 'running' ? 'pill-warn' : ''"
                >
                  {{ row.stages[s.key] }}
                </span>
                <span v-else class="tabular" style="color: var(--ink-muted);">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Streaming Log Console -->
    <div class="panel">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.65rem;">
        <h2 style="margin: 0; font-size: 1rem;">Snakemake Execution Log</h2>
        <div style="display: flex; gap: 0.4rem;">
          <button
            type="button"
            class="btn btn-sm"
            :class="logFilter === 'all' ? 'btn-primary' : 'btn-outline'"
            @click="logFilter = 'all'"
          >
            All Lines
          </button>
          <button
            type="button"
            class="btn btn-sm"
            :class="logFilter === 'issues' ? 'btn-danger' : 'btn-outline'"
            @click="logFilter = 'issues'"
          >
            Warnings &amp; Errors
          </button>
          <button type="button" class="btn btn-outline btn-sm" @click="emit('refresh')">
            <SolarIcon name="refresh-linear" :size="14" />
            <span>Refresh</span>
          </button>
        </div>
      </div>
      <pre class="terminal-log">{{ filteredLog.length ? filteredLog.join('\n') : 'No log lines yet. Launch a run from Stage & Pair.' }}</pre>
    </div>
  </div>
</template>

<style scoped>
.dag-rail {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 0.45rem;
}
.dag-node {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 0.12rem;
  padding: 0.6rem 0.35rem;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-well);
  color: var(--ink-muted);
}
.dag-node.done {
  background: var(--success-bg);
  border-color: #a8d5b5;
  color: var(--success);
}
.dag-node.active {
  background: var(--warn-bg);
  border-color: #f0d58a;
  color: var(--warn);
}
.dag-node.error {
  background: var(--danger-bg);
  border-color: #f2b5b1;
  color: var(--danger);
}
@media (max-width: 960px) {
  .dag-rail {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
