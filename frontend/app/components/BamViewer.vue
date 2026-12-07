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

const viewMode = ref<'tabular' | 'gosling'>('tabular')
const region = ref('')
const query = ref('')
const offset = ref(0)
const limit = 80
const loading = ref(false)
const errorMsg = ref('')
const reads = ref<BamRead[]>([])
const contigs = ref<ContigInfo[]>([])
const baiAvailable = ref(false)
const hasMore = ref(false)
const goslingEl = ref<HTMLElement | null>(null)
const goslingError = ref('')

async function loadTabular() {
  loading.value = true
  errorMsg.value = ''
  try {
    const data = await apiFetch<{
      reads: BamRead[]
      contigs: ContigInfo[]
      bai_available: boolean
      has_more: boolean
    }>(`/projects/${props.projectId}/preview/bam`, {
      query: { path: props.path, region: region.value, offset: offset.value, limit, q: query.value },
    })
    reads.value = data.reads
    contigs.value = data.contigs
    baiAvailable.value = data.bai_available
    hasMore.value = data.has_more
  } catch (e: any) {
    errorMsg.value = e?.message || 'Could not load BAM alignments'
  } finally {
    loading.value = false
  }
}

async function renderGosling() {
  if (!import.meta.client || !goslingEl.value) return
  goslingError.value = ''
  try {
    const gosling = await import('gosling.js')
    const base = useApiBase()
    const origin = window.location.origin
    const bamUrl = `${origin}${base}/projects/${props.projectId}/files/${props.path}`
    const baiUrl = `${bamUrl}.bai`
    const firstContig = contigs.value[0]?.name || 'chr1'
    const spec: any = {
      title: `${props.path.split('/').pop()} — HiGlass / Gosling Alignment View`,
      assembly: 'hg38',
      xDomain: region.value && region.value.includes(':')
        ? undefined
        : { chromosome: region.value || firstContig, interval: [1, 250000] },
      tracks: [
        {
          data: {
            type: 'bam',
            url: bamUrl,
            indexUrl: baiUrl,
            maxInsertSize: 5000,
          },
          mark: 'rect',
          x: { field: 'start', type: 'genomic' },
          xe: { field: 'end', type: 'genomic' },
          row: { field: 'strand', type: 'nominal' },
          color: { field: 'strand', type: 'nominal', range: ['#0d9488', '#0284c7'] },
          width: 900,
          height: 260,
        },
      ],
    }
    goslingEl.value.innerHTML = ''
    await gosling.embed(goslingEl.value, spec)
  } catch (e: any) {
    goslingError.value = e?.message || 'Gosling.js WebGL viewer could not initialize; use Tabular view.'
  }
}

watch(() => props.path, () => {
  offset.value = 0
  loadTabular()
}, { immediate: true })

watch(viewMode, async (mode) => {
  if (mode === 'gosling') {
    await nextTick()
    renderGosling()
  }
})

function jumpContig(name: string) {
  region.value = name
  offset.value = 0
  if (viewMode.value === 'tabular') loadTabular()
  else renderGosling()
}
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
          42basepairs Tabular
        </UButton>
        <UButton
          size="xs"
          :color="viewMode === 'gosling' ? 'primary' : 'neutral'"
          :variant="viewMode === 'gosling' ? 'solid' : 'ghost'"
          icon="i-lucide-activity"
          :disabled="!baiAvailable"
          @click="viewMode = 'gosling'"
        >
          Gosling / HiGlass Track
        </UButton>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <UInput
          v-model="region"
          placeholder="Region (e.g. chr17:7661779-7687550)"
          class="w-56 font-mono text-xs"
          @keydown.enter="offset = 0; viewMode === 'tabular' ? loadTabular() : renderGosling()"
        />
        <UInput
          v-if="viewMode === 'tabular'"
          v-model="query"
          placeholder="Search QNAME / CIGAR..."
          class="w-44 text-xs"
          @keydown.enter="offset = 0; loadTabular()"
        />
        <UButton size="xs" color="primary" @click="offset = 0; viewMode === 'tabular' ? loadTabular() : renderGosling()">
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

    <template v-if="viewMode === 'tabular'">
      <div class="flex items-center justify-between text-xs text-slate-500 font-mono">
        <span>Showing alignments {{ offset + 1 }}–{{ offset + reads.length }}</span>
        <div class="flex gap-1.5">
          <UButton size="xs" variant="outline" color="neutral" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - limit); loadTabular()">
            Prev
          </UButton>
          <UButton size="xs" variant="outline" color="neutral" :disabled="!hasMore || loading" @click="offset += limit; loadTabular()">
            Next
          </UButton>
        </div>
      </div>

      <div class="max-h-[56vh] overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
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
              <td class="px-2.5 py-1.5 truncate max-w-[300px] text-slate-500">{{ r.seq }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <template v-else>
      <UAlert v-if="goslingError" color="warning" variant="subtle" :title="goslingError" />
      <div
        ref="goslingEl"
        class="min-h-[340px] w-full rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 p-2 overflow-auto"
      />
    </template>
  </div>
</template>
