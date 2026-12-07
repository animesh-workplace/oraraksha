export function useApiBase(): string {
  const config = useRuntimeConfig()
  if (import.meta.client && config.public.desktopMode) {
    const custom = localStorage.getItem('oraraksha_api_base')
    if (custom && custom.trim()) {
      return custom.trim().replace(/\/+$/, '')
    }
    return 'http://127.0.0.1:8004/api'
  }
  return String(config.public.apiBase || '/oraraksha/api').replace(/\/+$/, '')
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
      msg = data.detail || msg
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
