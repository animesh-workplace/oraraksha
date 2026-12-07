<script setup lang="ts">
interface FastqRecord {
  id: string
  seq: string
  qual: string
  length: number
  gc_pct: number
  avg_q: number
}

const props = defineProps<{
  projectId: number
  path: string
}>()

const query = ref('')
const offset = ref(0)
const limit = 30
const loading = ref(false)
const errorMsg = ref('')
const records = ref<FastqRecord[]>([])
const hasMore = ref(false)

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const data = await apiFetch<{ records: FastqRecord[]; has_more: boolean }>(
      `/projects/${props.projectId}/preview/fastq`,
      { query: { path: props.path, offset: offset.value, limit, q: query.value } },
    )
    records.value = data.records
    hasMore.value = data.has_more
  } catch (e: any) {
    errorMsg.value = e?.message || 'Could not load FASTQ preview'
  } finally {
    loading.value = false
  }
}

watch(() => props.path, () => {
  offset.value = 0
  load()
}, { immediate: true })

function baseClass(ch: string): string {
  switch (ch.toUpperCase()) {
    case 'A': return 'text-emerald-600 dark:text-emerald-400'
    case 'C': return 'text-sky-600 dark:text-sky-400'
    case 'G': return 'text-amber-600 dark:text-amber-400'
    case 'T': return 'text-rose-600 dark:text-rose-400'
    default: return 'text-slate-400'
  }
}

function searchNow() {
  offset.value = 0
  load()
}
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center gap-2">
      <UInput
        v-model="query"
        placeholder="Filter read ID or sequence motif (e.g. ATCG)..."
        icon="i-lucide-search"
        class="flex-1 min-w-[240px]"
        @keydown.enter="searchNow"
      />
      <UButton color="primary" size="sm" @click="searchNow">Filter</UButton>
      <div class="flex items-center gap-1.5 ml-auto">
        <UButton size="xs" variant="outline" color="neutral" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - limit); load()">
          Prev
        </UButton>
        <span class="text-xs font-mono text-slate-500">Reads {{ offset + 1 }}–{{ offset + records.length }}</span>
        <UButton size="xs" variant="outline" color="neutral" :disabled="!hasMore || loading" @click="offset += limit; load()">
          Next
        </UButton>
      </div>
    </div>

    <UAlert v-if="errorMsg" color="error" variant="subtle" :title="errorMsg" />
    <div v-else-if="loading" class="py-10 text-center text-sm text-slate-500">Streaming FASTQ records...</div>

    <div v-else class="space-y-2 max-h-[62vh] overflow-y-auto pr-1">
      <div
        v-for="(rec, idx) in records"
        :key="rec.id + idx"
        class="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900 p-3 font-mono text-xs"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 mb-1.5">
          <span class="font-semibold text-slate-800 dark:text-slate-100 truncate">@{{ rec.id }}</span>
          <div class="flex items-center gap-2">
            <UBadge color="neutral" variant="subtle" size="xs">{{ rec.length }} bp</UBadge>
            <UBadge color="primary" variant="subtle" size="xs">GC {{ rec.gc_pct }}%</UBadge>
            <UBadge :color="rec.avg_q >= 30 ? 'success' : 'warning'" variant="subtle" size="xs">Avg Q{{ rec.avg_q }}</UBadge>
          </div>
        </div>
        <div class="overflow-x-auto whitespace-nowrap leading-relaxed tracking-wider">
          <span v-for="(ch, bi) in rec.seq.split('')" :key="bi" :class="baseClass(ch)">{{ ch }}</span>
        </div>
        <div class="overflow-x-auto whitespace-nowrap text-[11px] text-slate-400 mt-1">{{ rec.qual }}</div>
      </div>
      <div v-if="records.length === 0" class="py-8 text-center text-sm text-slate-500">No matching reads found.</div>
    </div>
  </div>
</template>
