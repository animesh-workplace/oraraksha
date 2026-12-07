export interface JobEventItem {
  id?: number
  stage: string
  sample_id: string
  rule_name: string
  state: string
  message: string
  progress_pct?: number
  project_status?: string
  created_at?: string
}

export function useJobStream(projectId: number) {
  const events = ref<JobEventItem[]>([])
  const connected = ref(false)
  let source: EventSource | null = null

  function start(onSnapshotOrEvent: (ev: { status?: string; current_stage?: string; progress_pct?: number; event?: JobEventItem }) => void) {
    if (!import.meta.client) return
    stop()
    const base = useApiBase()
    const url = `${base}/projects/${projectId}/events`
    source = new EventSource(url, { withCredentials: true })
    connected.value = true

    source.addEventListener('snapshot', (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data)
        onSnapshotOrEvent({
          status: data.status,
          current_stage: data.current_stage,
          progress_pct: data.progress_pct,
        })
      } catch {
        // ignore
      }
    })

    source.addEventListener('job_event', (e: MessageEvent) => {
      try {
        const ev = JSON.parse(e.data) as JobEventItem
        events.value.push(ev)
        onSnapshotOrEvent({
          status: ev.project_status,
          current_stage: ev.stage,
          progress_pct: ev.progress_pct,
          event: ev,
        })
        if (ev.state === 'finished' || ev.state === 'error' || ev.state === 'stopped') {
          stop()
        }
      } catch {
        // ignore
      }
    })

    source.onerror = () => {
      connected.value = false
    }
  }

  function stop() {
    if (source) {
      source.close()
      source = null
    }
    connected.value = false
  }

  onBeforeUnmount(stop)
  return { events, connected, start, stop }
}
