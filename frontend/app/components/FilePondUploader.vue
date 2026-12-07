<script setup lang="ts">
import * as FilePond from 'filepond'
import FilePondPluginFileValidateSize from 'filepond-plugin-file-validate-size'
import 'filepond/dist/filepond.min.css'

const props = defineProps<{
  projectId: number
  disabled?: boolean
}>()

const emit = defineEmits<{
  (e: 'uploaded', payload: { filename: string; samplesheetState?: string; samplesheetMessage?: string }): void
  (e: 'error', message: string): void
}>()

const inputEl = ref<HTMLInputElement | null>(null)
let pond: FilePond.FilePond | null = null

async function detectSheetKind(file: File): Promise<'samplesheet' | 'patients' | 'auto'> {
  const low = file.name.toLowerCase()
  if (!low.endsWith('.tsv') && !low.endsWith('.csv') && !low.endsWith('.txt')) {
    return 'auto'
  }
  try {
    const head = (await file.slice(0, 512).text()).toLowerCase()
    if (head.includes('tumor_id') && head.includes('normal_id')) return 'samplesheet'
    if (head.includes('sample_id') && head.includes('patient_name')) return 'patients'
  } catch {
    // fallback to filename heuristic
  }
  if (low.includes('sample')) return 'samplesheet'
  if (low.includes('patient')) return 'patients'
  return 'auto'
}

onMounted(() => {
  if (!import.meta.client || !inputEl.value) return
  FilePond.registerPlugin(FilePondPluginFileValidateSize)

  const base = useApiBase()
  const tokenState = useAuthToken()

  pond = FilePond.create(inputEl.value, {
    allowMultiple: true,
    allowRevert: false,
    disabled: Boolean(props.disabled),
    maxFileSize: 50 * 1024 * 1024 * 1024,
    credits: false,
    labelIdle:
      '<strong>Drop FASTQ, BED, or Samplesheet files here</strong><br><span style="font-size:0.82rem;color:#52606f;">or <span class="filepond--label-action">Browse</span> &middot; Streams in 25 MB resumable chunks</span>',
    server: {
      process: (_fieldName, file, _metadata, load, error, progress, abort) => {
        const controller = new AbortController()
        let aborted = false

        const run = async () => {
          try {
            const rawFile = file as File
            const kind = await detectSheetKind(rawFile)
            const authHeaders: Record<string, string> = {}
            const tok = tokenState.value || localStorage.getItem('oraraksha_bearer')
            if (tok) authHeaders['Authorization'] = `Bearer ${tok}`

            const initRes = await fetch(`${base}/projects/${props.projectId}/uploads/init`, {
              method: 'POST',
              credentials: 'include',
              signal: controller.signal,
              headers: { ...authHeaders, 'Content-Type': 'application/json' },
              body: JSON.stringify({ filename: rawFile.name, total_size: rawFile.size }),
            })
            if (!initRes.ok) {
              const errJson = await initRes.json().catch(() => ({}))
              throw new Error(errJson.detail || `Init failed (${initRes.status})`)
            }
            const initData = (await initRes.json()) as {
              upload_id: string
              chunk_size: number
              total_chunks: number
            }

            const totalChunks = Math.max(1, initData.total_chunks)
            let uploadedBytes = 0
            progress(true, 0, rawFile.size)

            for (let i = 0; i < totalChunks; i++) {
              if (aborted) return
              const start = i * initData.chunk_size
              const end = Math.min(rawFile.size, start + initData.chunk_size)
              const slice = rawFile.slice(start, end)
              const chunkRes = await fetch(
                `${base}/projects/${props.projectId}/uploads/${initData.upload_id}?chunk_index=${i}`,
                {
                  method: 'PATCH',
                  credentials: 'include',
                  signal: controller.signal,
                  headers: { ...authHeaders, 'Content-Type': 'application/octet-stream' },
                  body: slice,
                },
              )
              if (!chunkRes.ok) {
                const errJson = await chunkRes.json().catch(() => ({}))
                throw new Error(errJson.detail || `Chunk ${i + 1} failed (${chunkRes.status})`)
              }
              uploadedBytes = end
              progress(true, uploadedBytes, rawFile.size)
            }

            const compRes = await fetch(
              `${base}/projects/${props.projectId}/uploads/${initData.upload_id}/complete?kind=${encodeURIComponent(kind)}`,
              {
                method: 'POST',
                credentials: 'include',
                signal: controller.signal,
                headers: authHeaders,
              },
            )
            if (!compRes.ok) {
              const errJson = await compRes.json().catch(() => ({}))
              throw new Error(errJson.detail || `Finalize failed (${compRes.status})`)
            }
            const compData = (await compRes.json()) as {
              filename: string
              samplesheet_state?: string
              samplesheet_message?: string
            }
            load(compData.filename)
            emit('uploaded', {
              filename: compData.filename,
              samplesheetState: compData.samplesheet_state,
              samplesheetMessage: compData.samplesheet_message,
            })
          } catch (err) {
            if (aborted) return
            const msg = err instanceof Error ? err.message : String(err)
            emit('error', msg)
            error(msg)
          }
        }

        void run()
        return {
          abort: () => {
            aborted = true
            controller.abort()
            abort()
          },
        }
      },
    },
  })
})

watch(
  () => props.disabled,
  (val) => {
    pond?.setOptions({ disabled: Boolean(val) })
  },
)

onBeforeUnmount(() => {
  pond?.destroy()
  pond = null
})
</script>

<template>
  <div class="ora-filepond-wrap">
    <input ref="inputEl" type="file" multiple aria-label="Upload FASTQ, BED, or samplesheet files">
  </div>
</template>

<style>
.ora-filepond-wrap .filepond--root {
  font-family: var(--font-sans);
  margin-bottom: 0;
}
.ora-filepond-wrap .filepond--panel-root {
  background-color: var(--bg);
  border: 1.5px dashed var(--teal);
  border-radius: var(--radius-md);
}
.ora-filepond-wrap .filepond--drop-label {
  color: var(--ink);
  min-height: 6.2rem;
}
.ora-filepond-wrap .filepond--label-action {
  color: var(--teal-dark);
  text-decoration-color: var(--teal);
  font-weight: 600;
}
.ora-filepond-wrap .filepond--item-panel {
  background-color: var(--surface-dark);
}
.ora-filepond-wrap .filepond--drip-blob {
  background-color: var(--teal);
}
</style>
