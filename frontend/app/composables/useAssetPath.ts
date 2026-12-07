export function useAssetPath(path: string): string {
  const base = useRuntimeConfig().app.baseURL || '/'
  const cleanBase = base.endsWith('/') ? base : `${base}/`
  const cleanPath = path.replace(/^\/+/, '')
  return `${cleanBase}${cleanPath}`
}
