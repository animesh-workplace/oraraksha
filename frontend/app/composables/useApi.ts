export function useApiBase(): string {
  const config = useRuntimeConfig()
  if (import.meta.client && config.public.desktopMode) {
    const custom = localStorage.getItem('oraraksha_api_base')
    if (custom && custom.trim()) {
      const trimmed = custom.trim().replace(/\/+$/, '')
      // Only accept loopback origins (127.0.0.1 or localhost) on expected standalone ports.
      // Drop stale keys pointing at dead/foreign origins to prevent fetch failures.
      try {
        const url = new URL(trimmed)
        if ((url.hostname === '127.0.0.1' || url.hostname === 'localhost')
          && (url.port === '8003' || url.port === '8004' || url.port === '18003' || url.port === '18004')) {
          return trimmed
        }
      } catch {
        // invalid URL, drop it
      }
      localStorage.removeItem('oraraksha_api_base')
    }
  }
  return String(config.public.apiBase || '/api').replace(/\/+$/, '')
}

export function useAuthToken(): Ref<string | null> {
  return useState<string | null>('oraraksha_token', () => null)
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & { query?: Record<string, string | number> } = {},
): Promise<T> {
  const base = useApiBase()
  const token = useAuthToken().value
  let url = `${base}${path.startsWith('/') ? path : '/' + path}`
  if (options.query) {
    const qs = new URLSearchParams(
      Object.entries(options.query).map(([k, v]) => [k, String(v)]),
    ).toString()
    if (qs) url += `?${qs}`
  }

  const headers = new Headers(options.headers || {})
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  } else if (import.meta.client) {
    const saved = localStorage.getItem('oraraksha_bearer')
    if (saved) headers.set('Authorization', `Bearer ${saved}`)
  }
  if (options.body && !(options.body instanceof FormData) && !(options.body instanceof Blob) && !(options.body instanceof ArrayBuffer) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const res = await fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const data = await res.json()
      const detail = data.detail
      msg = typeof detail === 'string' ? detail : detail?.message || msg
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg)
  }
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('application/json')) {
    return (await res.json()) as T
  }
  return (await res.text()) as unknown as T
}
