export interface UploadProgress {
  filename: string
  pct: number
  status: 'pending' | 'uploading' | 'done' | 'error'
  error?: string
}

export function useChunkedUpload(projectId: number) {
  const items = ref<UploadProgress[]>([])
  const busy = ref(false)

  async function uploadFile(file: File, kind: string = 'auto'): Promise<{ samplesheet_state?: string; samplesheet_message?: string }> {
    const item: UploadProgress = reactive({ filename: file.name, pct: 0, status: 'uploading' })
    items.value.push(item)

    try {
      const init = await apiFetch<{
        upload_id: string
        chunk_size: number
        total_chunks: number
      }>(`/projects/${projectId}/uploads/init`, {
        method: 'POST',
        body: JSON.stringify({ filename: file.name, total_size: file.size }),
      })

      const totalChunks = Math.max(1, init.total_chunks)
      for (let i = 0; i < totalChunks; i++) {
        const start = i * init.chunk_size
        const end = Math.min(file.size, start + init.chunk_size)
        const slice = file.slice(start, end)
        await apiFetch(`/projects/${projectId}/uploads/${init.upload_id}`, {
          method: 'PATCH',
          query: { chunk_index: i },
          body: slice,
          headers: { 'Content-Type': 'application/octet-stream' },
        })
        item.pct = Math.round(((i + 1) / totalChunks) * 95)
      }

      const comp = await apiFetch<{
        samplesheet_state?: string
        samplesheet_message?: string
      }>(`/projects/${projectId}/uploads/${init.upload_id}/complete`, {
        method: 'POST',
        query: { kind },
      })
      item.pct = 100
      item.status = 'done'
      return comp
    } catch (err) {
      item.status = 'error'
      item.error = err instanceof Error ? err.message : String(err)
      throw err
    }
  }

  return { items, busy, uploadFile }
}
