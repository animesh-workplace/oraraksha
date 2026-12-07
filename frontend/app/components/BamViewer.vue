<script setup lang="ts">
interface BamRead {
  qname: string
  flag: number
  rname: string
  pos: number
  mapq: number
  cigar: string
  seq: string
}

interface ContigInfo {
  name: string
  length: number
  mapped: number
}

const props = defineProps<{
  projectId: number
  path: string
}>()

const viewMode = ref<'tabular' | 'tracks'>('tabular')
const region = ref('')
const query = ref('')
const offset = ref(0)
const limit = 120
const loading = ref(false)
const errorMsg = ref('')
const reads = ref<BamRead[]>([])
const contigs = ref<ContigInfo[]>([])
const hasMore = ref(false)
const hoveredRead = ref<BamRead | null>(null)

async function loadBam() {
  loading.value = true
  errorMsg.value = ''
  try {
    const data = await apiFetch<{
      reads: BamRead[]
      contigs: ContigInfo[]
      has_more: boolean
    }>(`/projects/${props.projectId}/preview/bam`, {
      query: { path: props.path, region: region.value, offset: offset.value, limit, q: query.value },
    })
    reads.value = data.reads
    contigs.value = data.contigs
    hasMore.value = data.has_more
  } catch (e: any) {
    errorMsg.value = e?.message || 'Could not load BAM alignments'
  } finally {
    loading.value = false
  }
}

watch(() => props.path, () => {
  offset.value = 0
  loadBam()
}, { immediate: true })

function jumpContig(name: string) {
  region.value = name
  offset.value = 0
  loadBam()
}

// Compute genomic window, stacked non-overlapping read rows, and coverage histogram for Tracks view
const trackLayout = computed(() => {
  const list = reads.value
  if (!list.length) return null
  const chr = list[0]!.rname
  const sameChr = list.filter((r) => r.rname === chr)
  const minPos = Math.min(...sameChr.map((r) => r.pos))
  const maxPos = Math.max(...sameChr.map((r) => r.pos + Math.max(r.seq.length, 50)))
  const span = Math.max(maxPos - minPos, 100)

  // Pack reads into non-overlapping lanes
  const laneEnds: number[] = []
  const placed = sameChr.map((r) => {
    const start = r.pos
    const end = r.pos + Math.max(r.seq.length, 30)
    let lane = laneEnds.findIndex((e) => e + 4 < start)
    if (lane === -1) {
      lane = laneEnds.length
      laneEnds.push(end)
    } else {
      laneEnds[lane] = end
    }
    const isRev = (r.flag & 16) !== 0
    return {
      read: r,
      lane,
      xPct: ((start - minPos) / span) * 100,
      wPct: Math.max(((end - start) / span) * 100, 0.6),
      isRev,
    }
  })

  // Coverage histogram (80 bins)
  const bins = 80
  const cov = new Array<number>(bins).fill(0)
  for (const p of placed) {
    const b0 = Math.max(0, Math.floor((p.xPct / 100) * bins))
    const b1 = Math.min(bins - 1, Math.floor(((p.xPct + p.wPct) / 100) * bins))
    for (let b = b0; b <= b1; b++) cov[b] = (cov[b] || 0) + 1
  }
  const maxCov = Math.max(...cov, 1)

  return {
    chr,
    minPos,
    maxPos,
    span,
    lanes: laneEnds.length,
    placed,
    cov,
    maxCov,
  }
})
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="inline-flex rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-100 dark:bg-slate-800">
        <UButton
          size="xs"
          :color="viewMode === 'tabular' ? 'primary' : 'neutral'"
          :variant="viewMode === 'tabular' ? 'solid' : 'ghost'"
          icon="i-lucide-table"
          @click="viewMode = 'tabular'"
        >
          Tabular
        </UButton>
        <UButton
          size="xs"
          :color="viewMode === 'tracks' ? 'primary' : 'neutral'"
          :variant="viewMode === 'tracks' ? 'solid' : 'ghost'"
          icon="i-lucide-activity"
          @click="viewMode = 'tracks'"
        >
          Tracks
        </UButton>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <UInput
          v-model="region"
          placeholder="Region (e.g. chr17:7661779-7687550)"
          class="w-60 font-mono text-xs"
          @keydown.enter="offset = 0; loadBam()"
        />
        <UInput
          v-model="query"
          placeholder="Search QNAME / CIGAR..."
          class="w-44 text-xs"
          @keydown.enter="offset = 0; loadBam()"
        />
        <UButton size="xs" color="primary" :loading="loading" @click="offset = 0; loadBam()">
          Go
        </UButton>
      </div>
    </div>

    <div v-if="contigs.length" class="flex flex-wrap items-center gap-1.5">
      <span class="text-xs text-slate-500 mr-1">Mapped contigs:</span>
      <UButton
        v-for="c in contigs.slice(0, 14)"
        :key="c.name"
        size="xs"
        :variant="region === c.name ? 'solid' : 'soft'"
        :color="region === c.name ? 'primary' : 'neutral'"
        class="font-mono"
        @click="jumpContig(c.name)"
      >
        {{ c.name }} ({{ c.mapped.toLocaleString() }})
      </UButton>
    </div>

    <UAlert v-if="errorMsg" color="error" variant="subtle" :title="errorMsg" />

    <div class="flex items-center justify-between text-xs text-slate-500 font-mono">
      <span>Showing alignments {{ offset + 1 }}–{{ offset + reads.length }}</span>
      <div class="flex gap-1.5">
        <UButton size="xs" variant="outline" color="neutral" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - limit); loadBam()">
          Prev
        </UButton>
        <UButton size="xs" variant="outline" color="neutral" :disabled="!hasMore || loading" @click="offset += limit; loadBam()">
          Next
        </UButton>
      </div>
    </div>

    <!-- Tabular View -->
    <div v-if="viewMode === 'tabular'" class="max-h-[68vh] overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
      <table class="w-full text-left font-mono text-xs">
        <thead class="sticky top-0 bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
          <tr>
            <th class="px-2.5 py-2">QNAME</th>
            <th class="px-2.5 py-2">FLAG</th>
            <th class="px-2.5 py-2">CHR</th>
            <th class="px-2.5 py-2">POS</th>
            <th class="px-2.5 py-2">MAPQ</th>
            <th class="px-2.5 py-2">CIGAR</th>
            <th class="px-2.5 py-2">SEQ</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
          <tr v-for="(r, i) in reads" :key="r.qname + i" class="hover:bg-slate-50 dark:hover:bg-slate-900/60">
            <td class="px-2.5 py-1.5 truncate max-w-[180px]">{{ r.qname }}</td>
            <td class="px-2.5 py-1.5">{{ r.flag }}</td>
            <td class="px-2.5 py-1.5 text-teal-600 dark:text-teal-400">{{ r.rname }}</td>
            <td class="px-2.5 py-1.5">{{ r.pos.toLocaleString() }}</td>
            <td class="px-2.5 py-1.5">{{ r.mapq }}</td>
            <td class="px-2.5 py-1.5">{{ r.cigar }}</td>
            <td class="px-2.5 py-1.5 truncate max-w-[360px] text-slate-500">{{ r.seq }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Interactive Coverage & Read Alignment Tracks View -->
    <div v-else class="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 p-4 space-y-3">
      <div v-if="!trackLayout" class="py-12 text-center text-sm text-slate-500">
        No mapped reads in this region. Pick a mapped contig above or adjust the region filter.
      </div>
      <template v-else>
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs font-mono text-slate-500">
          <div>
            <span class="font-semibold text-teal-600 dark:text-teal-400">{{ trackLayout.chr }}</span>:{{ trackLayout.minPos.toLocaleString() }}–{{ trackLayout.maxPos.toLocaleString() }}
            ({{ trackLayout.span.toLocaleString() }} bp &middot; {{ trackLayout.placed.length }} reads)
          </div>
          <div class="flex items-center gap-3">
            <span class="inline-flex items-center gap-1"><span class="h-2.5 w-2.5 rounded-sm bg-teal-500" /> Forward (+)</span>
            <span class="inline-flex items-center gap-1"><span class="h-2.5 w-2.5 rounded-sm bg-sky-500" /> Reverse (−)</span>
          </div>
        </div>

        <!-- Coverage Depth Track -->
        <div>
          <div class="text-[11px] font-mono text-slate-400 mb-1">Coverage Depth (max {{ trackLayout.maxCov }}x in window)</div>
          <div class="h-20 w-full flex items-end gap-px rounded bg-slate-50 dark:bg-slate-900 p-1 border border-slate-200/70 dark:border-slate-800">
            <div
              v-for="(c, bi) in trackLayout.cov"
              :key="bi"
              class="flex-1 bg-teal-500/80 dark:bg-teal-400/80 rounded-t-[1px] transition-all"
              :style="{ height: `${Math.max((c / trackLayout.maxCov) * 100, c > 0 ? 4 : 0)}%` }"
              :title="`Depth: ${c}x`"
            />
          </div>
        </div>

        <!-- Stacked Read Alignments Track -->
        <div>
          <div class="text-[11px] font-mono text-slate-400 mb-1">Aligned Reads (hover a read for details)</div>
          <div class="relative w-full max-h-[46vh] overflow-y-auto rounded bg-slate-50 dark:bg-slate-900 border border-slate-200/70 dark:border-slate-800 p-2">
            <div class="relative w-full" :style="{ height: `${Math.max(trackLayout.lanes * 12 + 12, 120)}px` }">
              <div
                v-for="(p, pi) in trackLayout.placed"
                :key="pi"
                class="absolute h-2 rounded-[2px] cursor-pointer transition-opacity hover:opacity-100"
                :class="p.isRev ? 'bg-sky-500/85' : 'bg-teal-500/85'"
                :style="{
                  left: `${p.xPct}%`,
                  width: `${p.wPct}%`,
                  top: `${p.lane * 12}px`,
                }"
                @mouseenter="hoveredRead = p.read"
                @mouseleave="hoveredRead = null"
              />
            </div>
          </div>
        </div>

        <!-- Hovered Read Inspector Bar -->
        <div class="min-h-[28px] rounded bg-slate-100 dark:bg-slate-900 px-3 py-1.5 font-mono text-xs text-slate-600 dark:text-slate-300">
          <template v-if="hoveredRead">
            <span class="font-semibold">{{ hoveredRead.qname }}</span>
            &middot; {{ hoveredRead.rname }}:{{ hoveredRead.pos.toLocaleString() }}
            &middot; MAPQ {{ hoveredRead.mapq }}
            &middot; CIGAR {{ hoveredRead.cigar }}
            &middot; FLAG {{ hoveredRead.flag }}
          </template>
          <span v-else class="text-slate-400">Hover any alignment bar above to inspect QNAME, position, MAPQ, and CIGAR.</span>
        </div>
      </template>
    </div>
  </div>
</template>
