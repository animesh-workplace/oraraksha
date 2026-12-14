function allowedDesktopPorts(config: ReturnType<typeof useRuntimeConfig>): Set<string> {
  const ports = new Set<string>(['3000'])
  for (const raw of [config.public.httpPort, config.public.apiPort]) {
    const n = Number(raw)
    if (Number.isInteger(n) && n > 0) {
      ports.add(String(n))
      if (n + 10_000 <= 65_535) ports.add(String(n + 10_000))
    }
  }
  try {
    const baseUrl = new URL(String(config.public.apiBase || ''))
    if (baseUrl.port) ports.add(baseUrl.port)
  } catch {
    // relative apiBase such as /api or /oraraksha/api
  }
  return ports
}

export function useApiBase(): string {
  const config = useRuntimeConfig()
  if (import.meta.client && config.public.desktopMode) {
    const custom = localStorage.getItem('oraraksha_api_base')
    if (custom && custom.trim()) {
      const trimmed = custom.trim().replace(/\/+$/, '')
      // Only accept loopback origins (127.0.0.1 or localhost) on configured standalone/fallback ports.
      // Drop stale keys pointing at dead/foreign origins to prevent fetch failures.
      try {
        const url = new URL(trimmed)
        const allowed = allowedDesktopPorts(config)
        if ((url.hostname === '127.0.0.1' || url.hostname === 'localhost') && allowed.has(url.port)) {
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
