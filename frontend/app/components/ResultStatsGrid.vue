<script setup lang="ts">
import * as echarts from 'echarts/core'
import { BarChart, HeatmapChart, LineChart, PieChart, ScatterChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ECharts } from 'echarts/core'

echarts.use([
  BarChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
])

export interface ProjectStats {
  pipeline: {
    completed_stages: number
    running_stages: number
    failed_stages: number
    total_stages: number
    completion_pct: number
    unlocked_files: number
    stages: Array<{
      id: string
      label: string
      status: string
      processed: number
      total: number
      outputs: number
      duration_sec: number | null
    }>
  }
  fastqc: {
    total_reads: number
    total_reads_m: number
    avg_gc_pct: number
    pass_modules: number
    warn_modules: number
    fail_modules: number
    samples: Array<{ name: string; reads_m: number; reads: number; gc_pct: number }>
  }
  coverage?: {
    mean_coverage: number | null
    mean_mq: number | null
    samples: Array<{ sample: string; mean_coverage: number | null; mean_mq: number | null }>
  }
  variants: {
    total_variants: number
    snv_count: number
    indel_count: number
    unique_genes: number
    consequences: Array<{ name: string; value: number }>
    top_genes: Array<{ gene: string; count: number }>
    per_sample: Array<{ sample: string; count: number }>
    vaf_depth?: Array<{
      gene: string
      sample: string
      origin: string
      vaf: number
      dp: number
      consequence: string
    }>
    clinsig?: {
      categories: string[]
      somatic: number[]
      germline: number[]
      pathogenic_total: number
    }
    oncoprint?: {
      genes: string[]
      samples: string[]
      cells: Array<{
        sample_idx: number
        gene_idx: number
        sample: string
        gene: string
        consequence: string
        origin: string
      }>
    }
  }
  storage: {
    total_mb: number
    breakdown: Array<{ name: string; mb: number }>
  }
}

const props = defineProps<{
  stats: ProjectStats
}>()

const colorMode = useColorMode()
const isDark = computed(() => colorMode.value === 'dark')

const readsEl = ref<HTMLElement | null>(null)
const variantsEl = ref<HTMLElement | null>(null)
const consEl = ref<HTMLElement | null>(null)
const genesEl = ref<HTMLElement | null>(null)
const coverageEl = ref<HTMLElement | null>(null)
const vafDepthEl = ref<HTMLElement | null>(null)
const clinsigEl = ref<HTMLElement | null>(null)
const oncoprintEl = ref<HTMLElement | null>(null)

const charts = new Map<string, ECharts>()
let ro: ResizeObserver | null = null

const fastqcTotalMods = computed(() =>
  props.stats.fastqc.pass_modules + props.stats.fastqc.warn_modules + props.stats.fastqc.fail_modules,
)
const fastqcPassPct = computed(() =>
  fastqcTotalMods.value ? Math.round((props.stats.fastqc.pass_modules / fastqcTotalMods.value) * 100) : 0,
)
const fastqcWarnPct = computed(() =>
  fastqcTotalMods.value ? Math.round((props.stats.fastqc.warn_modules / fastqcTotalMods.value) * 100) : 0,
)
const fastqcFailPct = computed(() =>
  fastqcTotalMods.value ? Math.max(0, 100 - fastqcPassPct.value - fastqcWarnPct.value) : 0,
)

const snvSharePct = computed(() => {
  const t = props.stats.variants.total_variants
  return t > 0 ? Math.round((props.stats.variants.snv_count / t) * 100) : 0
})

const consColors = ['#6366f1', '#38bdf8', '#34d399', '#fbbf24', '#fb7185', '#818cf8']

function mountChart(key: string, el: HTMLElement | null, option: any) {
  if (!el) return
  let inst = charts.get(key)
  if (!inst) {
    inst = echarts.init(el, undefined, { renderer: 'canvas' })
    charts.set(key, inst)
    ro?.observe(el)
  }
  inst.setOption(option, true)
}

function renderAll() {
  if (!import.meta.client) return
  const textMuted = isDark.value ? '#94a3b8' : '#64748b'
  const gridLine = isDark.value ? 'rgba(148,163,184,0.12)' : 'rgba(15,23,42,0.06)'
  const tipBg = isDark.value ? '#0f172a' : '#ffffff'
  const tipBorder = isDark.value ? '#334155' : '#e2e8f0'
  const tipText = isDark.value ? '#f1f5f9' : '#0f172a'

  const baseTooltip = {
    backgroundColor: tipBg,
    borderColor: tipBorder,
    borderWidth: 1,
    textStyle: { color: tipText, fontSize: 11, fontFamily: 'JetBrains Mono, monospace' },
  }

  // 1. Sequencing QC (Soft Mint-Emerald Bars)
  const fqs = props.stats.fastqc.samples || []
  mountChart('reads', readsEl.value, {
    tooltip: {
      ...baseTooltip,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params: any) => {
        const p = Array.isArray(params) ? params[0] : params
        const s = fqs[p.dataIndex]
        if (!s) return ''
        return `<b>${s.name}</b><br/>Reads: ${s.reads_m}M<br/>GC: ${s.gc_pct}%`
      },
    },
    grid: { left: 32, right: 8, top: 10, bottom: 22 },
    xAxis: {
      type: 'category',
      data: fqs.length ? fqs.map((s, i) => (s.name.length > 9 ? `S${i + 1}` : s.name)) : ['Pending'],
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      splitNumber: 3,
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10, formatter: '{value}M' },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 24,
        data: fqs.length ? fqs.map((s) => s.reads_m) : [0],
        itemStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: '#34d399' },
            { offset: 1, color: '#6ee7b7' },
          ]),
          borderRadius: [8, 8, 3, 3],
        },
      },
    ],
  })

  // 2. Rare Variant Burden per Sample (Soft Periwinkle-Indigo)
  const vSamples = props.stats.variants.per_sample || []
  mountChart('variants', variantsEl.value, {
    tooltip: { ...baseTooltip, trigger: 'axis' },
    grid: { left: 34, right: 10, top: 12, bottom: 22 },
    xAxis: {
      type: 'category',
      data: vSamples.length ? vSamples.map((s) => s.sample.slice(0, 10)) : ['Awaiting'],
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      splitNumber: 3,
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    series: [
      {
        name: 'Rare Variants',
        type: vSamples.length <= 2 ? 'bar' : 'line',
        barMaxWidth: 28,
        smooth: 0.35,
        symbol: 'circle',
        symbolSize: 7,
        lineStyle: { color: '#6366f1', width: 2.5 },
        itemStyle: { color: '#6366f1', borderRadius: [8, 8, 3, 3] },
        areaStyle:
          vSamples.length > 2
            ? {
                color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                  { offset: 0, color: 'rgba(99, 102, 241, 0.22)' },
                  { offset: 1, color: 'rgba(99, 102, 241, 0.01)' },
                ]),
              }
            : undefined,
        data: vSamples.length ? vSamples.map((s) => s.count) : [0],
      },
    ],
  })

  // 3. Variant Consequences Donut
  const cons = props.stats.variants.consequences || []
  mountChart('cons', consEl.value, {
    tooltip: { ...baseTooltip, trigger: 'item', formatter: '{b}: <b>{c}</b> ({d}%)' },
    color: consColors,
    series: [
      {
        type: 'pie',
        radius: ['54%', '84%'],
        center: ['50%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 6, borderColor: isDark.value ? '#0f172a' : '#ffffff', borderWidth: 2 },
        label: { show: false },
        data: cons.length
          ? cons
          : [{ name: 'Pending ANNOVAR', value: 1, itemStyle: { color: isDark.value ? '#334155' : '#e2e8f0' } }],
      },
    ],
  })

  // 4. Top Affected Genes (Soft Sky-Blue Horizontal Bars)
  const genes = [...(props.stats.variants.top_genes || [])].slice(0, 6).reverse()
  mountChart('genes', genesEl.value, {
    tooltip: { ...baseTooltip, trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 68, right: 20, top: 6, bottom: 8 },
    xAxis: { type: 'value', show: false },
    yAxis: {
      type: 'category',
      data: genes.length ? genes.map((g) => g.gene) : ['Pending'],
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 11, fontFamily: 'JetBrains Mono, monospace' },
    },
    series: [
      {
        type: 'bar',
        barWidth: 11,
        data: genes.length ? genes.map((g) => g.count) : [0],
        itemStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [
            { offset: 0, color: '#38bdf8' },
            { offset: 1, color: '#818cf8' },
          ]),
          borderRadius: [0, 8, 8, 0],
        },
        label: { show: genes.length > 0, position: 'right', color: textMuted, fontSize: 10 },
      },
    ],
  })

  // 5. Target Coverage & Mapping QC
  const covSamples = props.stats.coverage?.samples || []
  mountChart('coverage', coverageEl.value, {
    tooltip: {
      ...baseTooltip,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params: any) => {
        const p = Array.isArray(params) ? params[0] : params
        const s = covSamples[p.dataIndex]
        if (!s) return ''
        return `<b>${s.sample}</b><br/>Mean Depth: ${s.mean_coverage ?? '—'}x<br/>Mean MAPQ: ${s.mean_mq ?? '—'}`
      },
    },
    grid: { left: 40, right: 12, top: 14, bottom: 22 },
    xAxis: {
      type: 'category',
      data: covSamples.length ? covSamples.map((s) => (s.sample.length > 10 ? `${s.sample.slice(0, 9)}…` : s.sample)) : ['Pending'],
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      splitNumber: 3,
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10, formatter: '{value}x' },
    },
    series: [
      {
        name: 'Mean Coverage',
        type: 'bar',
        barMaxWidth: 26,
        data: covSamples.length ? covSamples.map((s) => s.mean_coverage ?? 0) : [0],
        itemStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: '#0ea5e9' },
            { offset: 1, color: '#38bdf8' },
          ]),
          borderRadius: [8, 8, 3, 3],
        },
      },
    ],
  })

  // 6. VAF vs. Read Depth Scatter
  const vafPts = props.stats.variants.vaf_depth || []
  const somPts = vafPts.filter((p) => p.origin === 'Somatic')
  const germPts = vafPts.filter((p) => p.origin === 'Germline')
  mountChart('vafDepth', vafDepthEl.value, {
    tooltip: {
      ...baseTooltip,
      trigger: 'item',
      formatter: (params: any) => {
        const d = params.data?.meta
        if (!d) return ''
        return `<b>${d.gene}</b> (${d.origin})<br/>Sample: ${d.sample}<br/>VAF: <b>${d.vaf}%</b> · Depth: <b>${d.dp}x</b><br/>${d.consequence}`
      },
    },
    legend: {
      top: 0,
      right: 4,
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: textMuted, fontSize: 10 },
    },
    grid: { left: 40, right: 14, top: 26, bottom: 26 },
    xAxis: {
      type: 'value',
      name: 'Depth (x)',
      nameLocation: 'middle',
      nameGap: 16,
      nameTextStyle: { color: textMuted, fontSize: 10 },
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      splitNumber: 4,
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10, formatter: '{value}%' },
    },
    series: [
      {
        name: 'Somatic',
        type: 'scatter',
        symbolSize: 7,
        itemStyle: { color: '#6366f1', opacity: 0.85 },
        data: somPts.map((p) => ({ value: [p.dp, p.vaf], meta: p })),
      },
      {
        name: 'Germline',
        type: 'scatter',
        symbolSize: 7,
        itemStyle: { color: '#10b981', opacity: 0.85 },
        data: germPts.map((p) => ({ value: [p.dp, p.vaf], meta: p })),
      },
    ],
  })

  // 7. Clinical Significance (ClinVar: Somatic vs. Germline)
  const clin = props.stats.variants.clinsig
  const clinCats = clin?.categories || ['Pathogenic', 'Likely Pathogenic', 'VUS / Conflicting', 'Benign / Likely Benign', 'Unannotated']
  const clinShort = ['Pathogenic', 'Likely Path.', 'VUS / Confl.', 'Benign', 'Unannotated']
  mountChart('clinsig', clinsigEl.value, {
    tooltip: { ...baseTooltip, trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: {
      top: 0,
      right: 4,
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: textMuted, fontSize: 10 },
    },
    grid: { left: 82, right: 16, top: 24, bottom: 16 },
    xAxis: {
      type: 'value',
      splitNumber: 3,
      splitLine: { lineStyle: { color: gridLine } },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'category',
      data: [...clinShort].reverse(),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    series: [
      {
        name: 'Somatic',
        type: 'bar',
        stack: 'clin',
        barWidth: 12,
        itemStyle: { color: '#f43f5e', borderRadius: [0, 4, 4, 0] },
        data: clin ? [...clin.somatic].reverse() : clinCats.map(() => 0),
      },
      {
        name: 'Germline',
        type: 'bar',
        stack: 'clin',
        barWidth: 12,
        itemStyle: { color: '#14b8a6', borderRadius: [0, 4, 4, 0] },
        data: clin ? [...clin.germline].reverse() : clinCats.map(() => 0),
      },
    ],
  })

  // 8. Cohort OncoPrint Matrix
  const onco = props.stats.variants.oncoprint
  const oSamples = onco?.samples || []
  const oGenes = [...(onco?.genes || [])].reverse()
  const oGeneCount = oGenes.length
  const consColorCode = (c: string) => {
    const low = c.toLowerCase()
    if (low.includes('frameshift') || low.includes('stop')) return 3
    if (low.includes('splic')) return 2
    if (low.includes('nonsynonymous')) return 1
    return 0
  }
  const heatData = (onco?.cells || []).map((cell) => ({
    value: [cell.sample_idx, oGeneCount - 1 - cell.gene_idx, consColorCode(cell.consequence)],
    meta: cell,
  }))
  mountChart('oncoprint', oncoprintEl.value, {
    tooltip: {
      ...baseTooltip,
      position: 'top',
      formatter: (params: any) => {
        const m = params.data?.meta
        if (!m) return ''
        return `<b>${m.gene}</b> · ${m.sample}<br/>Origin: ${m.origin}<br/>Type: ${m.consequence}`
      },
    },
    grid: { left: 68, right: 12, top: 8, bottom: 24 },
    xAxis: {
      type: 'category',
      data: oSamples.length ? oSamples.map((s) => (s.length > 9 ? `${s.slice(0, 8)}…` : s)) : ['Pending'],
      splitArea: { show: true, areaStyle: { color: [isDark.value ? 'rgba(30,41,59,0.35)' : 'rgba(241,245,249,0.6)', 'transparent'] } },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10 },
    },
    yAxis: {
      type: 'category',
      data: oGenes.length ? oGenes : ['Pending'],
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: textMuted, fontSize: 10, fontFamily: 'JetBrains Mono, monospace' },
    },
    visualMap: {
      show: false,
      type: 'piecewise',
      pieces: [
        { value: 3, color: '#e11d48', label: 'Truncating' },
        { value: 2, color: '#f59e0b', label: 'Splicing' },
        { value: 1, color: '#6366f1', label: 'Missense' },
        { value: 0, color: '#38bdf8', label: 'Other' },
      ],
    },
    series: [
      {
        type: 'heatmap',
        data: heatData,
        itemStyle: {
          borderColor: isDark.value ? '#0f172a' : '#ffffff',
          borderWidth: 2,
          borderRadius: 4,
        },
      },
    ],
  })
}

onMounted(() => {
  ro = new ResizeObserver(() => {
    for (const c of charts.values()) c.resize()
  })
  nextTick(renderAll)
})

watch(
  [() => props.stats, isDark],
  () => {
    nextTick(renderAll)
  },
  { deep: true },
)

onBeforeUnmount(() => {
  ro?.disconnect()
  for (const c of charts.values()) c.dispose()
  charts.clear()
})
</script>

<template>
  <section class="space-y-3.5">
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-2">
        <UIcon name="i-lucide-bar-chart-3" class="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
        <h2 class="text-sm font-bold tracking-tight text-slate-900 dark:text-white">
          Analysis Telemetry &amp; Result Metrics
        </h2>
      </div>
    </div>

    <!-- Clean 2x2 Soothing Squircle Bento Grid -->
    <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
      <!-- Card 1: Sequencing QC -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-3">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-emerald-50 dark:bg-emerald-950/70 text-emerald-600 dark:text-emerald-400">
                <UIcon name="i-lucide-activity" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Sequencing QC</span>
            </div>
            <span class="rounded-[10px] bg-emerald-50 dark:bg-emerald-950/60 px-2.5 py-0.5 text-[11px] font-mono text-emerald-700 dark:text-emerald-300">
              FastQC
            </span>
          </div>

          <div class="grid grid-cols-3 gap-2 mb-3">
            <div>
              <div class="text-2xl font-bold tabular-nums text-emerald-600 dark:text-emerald-400">
                {{ stats.fastqc.total_reads_m }}<span class="text-xs font-normal text-slate-400 ml-0.5">M</span>
              </div>
              <div class="text-[11px] text-slate-500">Total Reads</div>
            </div>
            <div>
              <div class="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {{ stats.fastqc.avg_gc_pct }}<span class="text-xs font-normal text-slate-400 ml-0.5">%</span>
              </div>
              <div class="text-[11px] text-slate-500">Mean GC</div>
            </div>
            <div>
              <div class="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {{ fastqcPassPct }}<span class="text-xs font-normal text-slate-400 ml-0.5">%</span>
              </div>
              <div class="text-[11px] text-slate-500">QC Pass</div>
            </div>
          </div>

          <div ref="readsEl" class="h-[130px] w-full" />
        </div>

        <!-- Segmented Pass/Warn/Fail bar -->
        <div class="mt-3 space-y-1.5">
          <div class="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div class="bg-emerald-400 transition-all" :style="{ width: `${fastqcPassPct}%` }" />
            <div class="bg-amber-300 transition-all" :style="{ width: `${fastqcWarnPct}%` }" />
            <div class="bg-rose-400 transition-all" :style="{ width: `${fastqcFailPct}%` }" />
          </div>
          <div class="flex items-center justify-between text-[11px] font-mono text-slate-500">
            <span class="inline-flex items-center gap-1.5"><span class="h-2 w-2 rounded-full bg-emerald-400" /> {{ stats.fastqc.pass_modules }} Pass</span>
            <span class="inline-flex items-center gap-1.5"><span class="h-2 w-2 rounded-full bg-amber-300" /> {{ stats.fastqc.warn_modules }} Warn</span>
            <span class="inline-flex items-center gap-1.5"><span class="h-2 w-2 rounded-full bg-rose-400" /> {{ stats.fastqc.fail_modules }} Fail</span>
          </div>
        </div>
      </div>

      <!-- Card 2: Rare Variant Burden -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-3">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-indigo-50 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
                <UIcon name="i-lucide-dna" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Rare Variant Burden</span>
            </div>
            <span class="rounded-[10px] bg-indigo-50 dark:bg-indigo-950/60 px-2.5 py-0.5 text-[11px] font-mono text-indigo-700 dark:text-indigo-300">
              ANNOVAR
            </span>
          </div>

          <div class="grid grid-cols-3 gap-2 mb-3">
            <div>
              <div class="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {{ stats.variants.total_variants }}
              </div>
              <div class="text-[11px] text-slate-500">Rare Calls</div>
            </div>
            <div>
              <div class="text-2xl font-bold tabular-nums text-indigo-600 dark:text-indigo-400">
                {{ stats.variants.snv_count }}
              </div>
              <div class="text-[11px] text-slate-500">SNVs ({{ snvSharePct }}%)</div>
            </div>
            <div>
              <div class="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {{ stats.variants.indel_count }}
              </div>
              <div class="text-[11px] text-slate-500">Indels</div>
            </div>
          </div>

          <div ref="variantsEl" class="h-[130px] w-full" />
        </div>

        <div class="mt-3 rounded-[14px] bg-indigo-50/55 dark:bg-slate-800/70 px-3.5 py-2 text-[11px] text-slate-600 dark:text-slate-300">
          <span v-if="stats.variants.total_variants > 0">
            Exonic &amp; splicing rare variants parsed across <strong>{{ stats.variants.per_sample.length }}</strong> output table(s).
          </span>
          <span v-else>
            Variant counts populate automatically once ANNOVAR filtering completes.
          </span>
        </div>
      </div>

      <!-- Card 3: Variant Consequences -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-3">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-amber-50 dark:bg-amber-950/70 text-amber-600 dark:text-amber-400">
                <UIcon name="i-lucide-pie-chart" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Variant Consequences</span>
            </div>
            <span class="rounded-[10px] bg-slate-100 dark:bg-slate-800 px-2.5 py-0.5 text-[11px] font-mono text-slate-600 dark:text-slate-300">
              {{ stats.variants.unique_genes }} genes
            </span>
          </div>

          <div class="grid grid-cols-12 items-center gap-3">
            <div ref="consEl" class="col-span-5 h-[155px] w-full" />
            <div class="col-span-7 space-y-2">
              <div
                v-for="(item, idx) in stats.variants.consequences.slice(0, 5)"
                :key="item.name"
                class="flex items-center justify-between gap-2 text-xs"
              >
                <span class="inline-flex items-center gap-2 truncate text-slate-600 dark:text-slate-300">
                  <span
                    class="h-2.5 w-2.5 rounded-full shrink-0"
                    :style="{ backgroundColor: consColors[idx % consColors.length] }"
                  />
                  <span class="truncate">{{ item.name }}</span>
                </span>
                <span class="font-mono font-semibold text-slate-900 dark:text-white">{{ item.value }}</span>
              </div>
              <div v-if="!stats.variants.consequences.length" class="text-xs text-slate-400">
                Waiting for annotation results...
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Card 4: Top Affected Genes -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-2">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-sky-50 dark:bg-sky-950/70 text-sky-600 dark:text-sky-400">
                <UIcon name="i-lucide-trending-up" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Top Affected Genes</span>
            </div>
            <span
              v-if="stats.variants.top_genes.length"
              class="rounded-[10px] bg-sky-50 dark:bg-sky-950/60 px-2.5 py-0.5 text-[11px] font-mono text-sky-700 dark:text-sky-300"
            >
              #1 {{ stats.variants.top_genes[0].gene }}
            </span>
          </div>

          <div ref="genesEl" class="h-[160px] w-full" />
        </div>
      </div>

      <!-- Card 5: Target Coverage & Mapping QC -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-3">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-sky-50 dark:bg-sky-950/70 text-sky-600 dark:text-sky-400">
                <UIcon name="i-lucide-layers" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Target Coverage QC</span>
            </div>
            <span class="rounded-[10px] bg-sky-50 dark:bg-sky-950/60 px-2.5 py-0.5 text-[11px] font-mono text-sky-700 dark:text-sky-300">
              MapInsights
            </span>
          </div>

          <div class="grid grid-cols-2 gap-2 mb-3">
            <div>
              <div class="text-2xl font-bold tabular-nums text-sky-600 dark:text-sky-400">
                {{ stats.coverage?.mean_coverage ?? '—' }}<span v-if="stats.coverage?.mean_coverage != null" class="text-xs font-normal text-slate-400 ml-0.5">x</span>
              </div>
              <div class="text-[11px] text-slate-500">Mean Target Depth</div>
            </div>
            <div>
              <div class="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {{ stats.coverage?.mean_mq ?? '—' }}
              </div>
              <div class="text-[11px] text-slate-500">Mean Mapping Quality</div>
            </div>
          </div>

          <div ref="coverageEl" class="h-[140px] w-full" />
        </div>
      </div>

      <!-- Card 6: VAF vs. Read Depth -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-2">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-violet-50 dark:bg-violet-950/70 text-violet-600 dark:text-violet-400">
                <UIcon name="i-lucide-scatter-chart" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">VAF vs. Read Depth</span>
            </div>
            <span class="rounded-[10px] bg-violet-50 dark:bg-violet-950/60 px-2.5 py-0.5 text-[11px] font-mono text-violet-700 dark:text-violet-300">
              {{ stats.variants.vaf_depth?.length ?? 0 }} calls
            </span>
          </div>

          <div ref="vafDepthEl" class="h-[190px] w-full" />
        </div>
      </div>

      <!-- Card 7: Clinical Significance (ClinVar) -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-2">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-rose-50 dark:bg-rose-950/70 text-rose-600 dark:text-rose-400">
                <UIcon name="i-lucide-shield-alert" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Clinical Significance (ClinVar)</span>
            </div>
            <span class="rounded-[10px] bg-rose-50 dark:bg-rose-950/60 px-2.5 py-0.5 text-[11px] font-mono text-rose-700 dark:text-rose-300">
              {{ stats.variants.clinsig?.pathogenic_total ?? 0 }} Path / LP
            </span>
          </div>

          <div ref="clinsigEl" class="h-[190px] w-full" />
        </div>
      </div>

      <!-- Card 8: Cohort OncoPrint -->
      <div class="card-lift rounded-[22px] bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-800 shadow-[0_8px_28px_-14px_rgba(30,41,59,0.08)] p-5 flex flex-col justify-between">
        <div>
          <div class="flex items-center justify-between mb-2">
            <div class="flex items-center gap-2.5">
              <span class="inline-flex h-8 w-8 items-center justify-center rounded-[11px] bg-amber-50 dark:bg-amber-950/70 text-amber-600 dark:text-amber-400">
                <UIcon name="i-lucide-grid-3x3" class="h-4 w-4" />
              </span>
              <span class="font-semibold text-sm text-slate-900 dark:text-white">Cohort OncoPrint</span>
            </div>
            <div class="flex items-center gap-2 text-[10px] font-mono text-slate-500 dark:text-slate-400">
              <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-sm bg-rose-600" />Trunc</span>
              <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-sm bg-amber-500" />Splice</span>
              <span class="inline-flex items-center gap-1"><span class="h-2 w-2 rounded-sm bg-indigo-500" />Missense</span>
            </div>
          </div>

          <div ref="oncoprintEl" class="h-[190px] w-full" />
        </div>
      </div>
    </div>
  </section>
</template>
