<script setup lang="ts">
const props = defineProps<{
  open: boolean
  projectId: number
  projectDir?: string | null
  path: string | null
}>()

const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
}>()

const isOpen = computed({
  get: () => props.open,
  set: (v) => emit('update:open', v),
})

const fileKind = computed(() => {
  const low = (props.path || '').toLowerCase()
  if (low.endsWith('.fastq.gz') || low.endsWith('.fastq') || low.endsWith('.fq.gz') || low.endsWith('.fq')) return 'fastq'
  if (low.endsWith('.bam')) return 'bam'
  if (low.endsWith('.pdf')) return 'pdf'
  if (low.endsWith('.html')) return 'html'
  if (low.endsWith('.csv') || low.endsWith('.tsv') || low.endsWith('.vcf') || low.endsWith('.vcf.gz') || low.endsWith('.bed')) return 'table'
  return 'download'
})

const fileUrl = computed(() => {
  if (!props.path) return ''
  return `${useApiBase()}/projects/${props.projectId}/files/${props.path}`
})

const isDesktopApp = computed(() => import.meta.client && Boolean((window as any).__TAURI__?.core?.invoke))
const folderError = ref<string | null>(null)

async function openFolder() {
  if (!props.path) return
  folderError.value = null
  const tauri = (window as any).__TAURI__
  if (tauri?.core?.invoke) {
    try {
      await tauri.core.invoke('open_file_location', {
        projectDir: props.projectDir || null,
        relPath: props.path,
      })
    } catch (e: any) {
      const msg = e?.message || String(e)
      console.error('open_file_location failed:', msg)
      folderError.value = msg
    }
  }
}

const tableQuery = ref('')
const tableCols = ref<string[]>([])
const tableRows = ref<Record<string, string>[]>([])
const tableLoading = ref(false)

async function loadTable() {
  if (!props.path || fileKind.value !== 'table') return
  tableLoading.value = true
  try {
    const data = await apiFetch<{ columns: string[]; rows: Record<string, string>[] }>(
      `/projects/${props.projectId}/preview/table`,
      { query: { path: props.path, limit: 200, q: tableQuery.value } },
    )
    tableCols.value = data.columns
    tableRows.value = data.rows
  } finally {
    tableLoading.value = false
  }
}

watch(() => [props.open, props.path], () => {
  if (props.open && fileKind.value === 'table') loadTable()
})
</script>

<template>
  <USlideover
    v-model:open="isOpen"
    side="right"
    :title="path || 'File Preview'"
    :ui="{ content: 'w-[60vw] max-w-[60vw] sm:max-w-[60vw]', overlay: 'backdrop-blur-sm bg-slate-900/40' }"
  >
    <template #body>
      <div v-if="path" class="h-full flex flex-col gap-3">
        <div class="flex items-center justify-between gap-2 pb-2 border-b border-slate-200 dark:border-slate-800">
          <span class="font-mono text-xs text-slate-500 truncate">{{ path }}</span>
          <UButton
            v-if="isDesktopApp"
            size="xs"
            variant="outline"
            color="neutral"
            icon="i-lucide-folder-open"
            class="btn-press-bounce"
            @click="openFolder"
          >
            Open Folder
          </UButton>
          <span v-if="folderError" class="text-xs text-red-600 dark:text-red-400 font-mono truncate block mt-1">{{ folderError }}</span>
          <UButton
            v-else
            :to="`${fileUrl}?download=1`"
            target="_blank"
            external
            size="xs"
            variant="outline"
            color="neutral"
            icon="i-lucide-download"
            class="btn-press-bounce"
          >
            Download
          </UButton>
          <UButton
            size="xs"
            variant="ghost"
            color="neutral"
            icon="i-lucide-x"
            class="btn-press-bounce"
            @click="isOpen = false"
          />
        </div>

        <FastqViewer v-if="fileKind === 'fastq'" :project-id="projectId" :path="path" />
        <BamViewer v-else-if="fileKind === 'bam'" :project-id="projectId" :path="path" />

        <div v-else-if="fileKind === 'table'" class="space-y-3">
          <div class="flex gap-2">
            <UInput v-model="tableQuery" placeholder="Search variants, genes, coordinates..." class="flex-1" @keydown.enter="loadTable" />
            <UButton size="sm" color="primary" class="btn-press-bounce" @click="loadTable">Search</UButton>
          </div>
          <div v-if="tableLoading" class="py-8 text-center text-sm text-slate-500">Loading rows...</div>
          <div v-else class="max-h-[78vh] overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
            <table class="w-full text-left font-mono text-xs">
              <thead class="sticky top-0 bg-slate-100 dark:bg-slate-800">
                <tr>
                  <th v-for="col in tableCols" :key="col" class="px-2.5 py-2 whitespace-nowrap">{{ col }}</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
                <tr v-for="(r, ri) in tableRows" :key="ri" class="hover:bg-slate-50 dark:hover:bg-slate-900/60">
                  <td v-for="col in tableCols" :key="col" class="px-2.5 py-1.5 whitespace-nowrap max-w-[260px] truncate">{{ r[col] }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <iframe
          v-else-if="fileKind === 'html' || fileKind === 'pdf'"
          :src="fileUrl"
          class="w-full h-[84vh] rounded-lg border border-slate-200 dark:border-slate-800 bg-white"
        />

        <div v-else class="py-10 text-center text-sm text-slate-500">
          Binary archive — use <strong>{{ isDesktopApp ? 'Open Folder' : 'Download' }}</strong> above.
        </div>
      </div>
    </template>
  </USlideover>
</template>
