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
const limit = 100
const loading = ref(false)
const errorMsg = ref('')
const reads = ref<BamRead[]>([])
const contigs = ref<ContigInfo[]>([])
const baiAvailable = ref(false)
const hasMore = ref(false)

const igvEl = ref<HTMLElement | null>(null)
const igvLoading = ref(false)
const igvError = ref('')
let igvBrowser: any = null

async function loadBam() {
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

function defaultLocus(): string {
  if (region.value.trim()) return region.value.trim()
  const first = reads.value[0]
  if (first && first.rname && first.pos > 0) {
    const start = Math.max(1, first.pos - 150)
    const end = first.pos + 450
    return `${first.rname}:${start}-${end}`
  }
  return contigs.value[0]?.name || 'chr1:1-50000'
}

async function destroyIgv() {
  if (igvBrowser) {
    try {
      const igvMod = await import('igv')
      const igv = (igvMod as any).default || igvMod
      igv.removeBrowser(igvBrowser)
    } catch {
      // ignore cleanup error
    }
    igvBrowser = null
  }
}

async function mountIgv() {
  if (!import.meta.client || !igvEl.value) return
  igvLoading.value = true
  igvError.value = ''
  try {
    await destroyIgv()
    const igvMod = await import('igv')
    const igv = (igvMod as any).default || igvMod
    const base = useApiBase()
    const apiPrefix = base.startsWith('http') ? base : `${window.location.origin}${base}`
    const fastaURL = `${apiPrefix}/reference/hg38/GRCh38.p14.genome.fa`
    const indexURL = `${apiPrefix}/reference/hg38/GRCh38.p14.genome.fa.fai`
    const bamURL = `${apiPrefix}/projects/${props.projectId}/files/${props.path}`
    const baiURL = `${bamURL}.bai`

    const tracks: any[] = [
      {
        name: props.path.split('/').pop() || 'Alignments',
        type: 'alignment',
        format: 'bam',
        url: bamURL,
        indexURL: baiURL,
        height: 440,
        displayMode: 'EXPANDED',
        colorBy: 'strand',
      },
    ]

    // Overlay target.bed if present in the project
    const bedURL = `${apiPrefix}/projects/${props.projectId}/files/target.bed`
    try {
      const headRes = await fetch(bedURL, { method: 'HEAD' })
      if (headRes.ok) {
        tracks.push({
          name: 'Target Regions (BED)',
          type: 'annotation',
          format: 'bed',
          url: bedURL,
          color: '#0d9488',
          height: 55,
        })
      }
    } catch {
      // optional BED overlay
    }

    igvEl.value.innerHTML = ''
    igvBrowser = await igv.createBrowser(igvEl.value, {
      reference: {
        id: 'hg38',
        name: 'Human (GRCh38.p14)',
        fastaURL,
        indexURL,
      },
      locus: defaultLocus(),
      tracks,
    })
  } catch (e: any) {
    igvError.value = e?.message || 'Failed to initialize IGV track viewer'
  } finally {
    igvLoading.value = false
  }
}

watch(() => props.path, async () => {
  offset.value = 0
  await loadBam()
  if (viewMode.value === 'tracks') {
    await nextTick()
    mountIgv()
  }
}, { immediate: true })

watch(viewMode, async (mode) => {
  if (mode === 'tracks') {
    await nextTick()
    mountIgv()
  } else {
    await destroyIgv()
  }
})

onBeforeUnmount(() => {
  destroyIgv()
})

async function jumpContig(name: string) {
  region.value = name
  offset.value = 0
  await loadBam()
  if (viewMode.value === 'tracks' && igvBrowser) {
    const first = reads.value[0]
    const locus = first && first.rname === name
      ? `${name}:${Math.max(1, first.pos - 150)}-${first.pos + 450}`
      : name
    igvBrowser.search(locus)
  }
}

async function applyRegion() {
  offset.value = 0
  await loadBam()
  if (viewMode.value === 'tracks' && igvBrowser && region.value.trim()) {
    igvBrowser.search(region.value.trim())
  }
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
          Tabular
        </UButton>
        <UButton
          size="xs"
          :color="viewMode === 'tracks' ? 'primary' : 'neutral'"
          :variant="viewMode === 'tracks' ? 'solid' : 'ghost'"
          icon="i-lucide-activity"
          :disabled="!baiAvailable"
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
          @keydown.enter="applyRegion"
        />
        <UInput
          v-if="viewMode === 'tabular'"
          v-model="query"
          placeholder="Search QNAME / CIGAR..."
          class="w-44 text-xs"
          @keydown.enter="applyRegion"
        />
        <UButton size="xs" color="primary" :loading="loading" @click="applyRegion">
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

    <!-- Tabular View -->
    <template v-if="viewMode === 'tabular'">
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

      <div class="max-h-[68vh] overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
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
    </template>

    <!-- IGV.js Tracks View -->
    <div v-else class="rounded-lg border border-slate-200 dark:border-slate-800 bg-white p-2 min-h-[560px]">
      <UAlert v-if="igvError" color="error" variant="subtle" :title="igvError" class="mb-2" />
      <div v-if="igvLoading" class="py-6 text-center text-sm text-slate-500">Loading IGV tracks...</div>
      <div ref="igvEl" class="w-full" />
    </div>
  </div>
</template>
