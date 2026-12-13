import { apiFetch } from './useApi'

export interface LicenseStatus {
  state: 'none' | 'valid' | 'offline' | 'exhausted' | 'invalid'
  remaining: number | null
  expires_at: string | null
  label: string
  message: string
}

const browserFingerprintKey = 'oraraksha_license_fingerprint'

function getBrowserFingerprint(): string {
  let fingerprint = localStorage.getItem(browserFingerprintKey)
  if (!fingerprint) {
    fingerprint = globalThis.crypto?.randomUUID?.()
      ?? `browser-${Date.now()}-${Math.random().toString(36).slice(2)}`
    localStorage.setItem(browserFingerprintKey, fingerprint)
  }
  return fingerprint
}

function tauriInvoke() {
  if (!import.meta.client) return null
  return (window as any).__TAURI__?.core?.invoke as
    | (<T>(command: string, args?: Record<string, unknown>) => Promise<T>)
    | undefined
}

function messageFromError(error: any): string {
  const detail = error?.data?.detail ?? error?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail.message === 'string') return detail.message
  return String(error?.message || error)
}

export function useLicenseStatus() {
  const licenseStatus = useState<LicenseStatus>('oraraksha_license_status', () => ({
    state: 'none',
    remaining: null,
    expires_at: null,
    label: '',
    message: 'No access key activated.'
  }))
  const isLoading = useState<boolean>('oraraksha_license_loading', () => false)

  async function refresh() {
    if (!import.meta.client) return
    isLoading.value = true
    try {
      const invoke = tauriInvoke()
      if (invoke) {
        licenseStatus.value = await invoke<LicenseStatus>('license_status')
      } else {
        licenseStatus.value = await apiFetch<LicenseStatus>('/license/browser/status', {
          method: 'POST',
          body: JSON.stringify({ fingerprint: getBrowserFingerprint() })
        })
      }
    } catch (error: any) {
      licenseStatus.value = {
        state: 'invalid',
        remaining: null,
        expires_at: null,
        label: '',
        message: messageFromError(error)
      }
    } finally {
      isLoading.value = false
    }
  }

  async function activate(key: string) {
    if (!import.meta.client) throw new Error('Access key activation is only available in the app.')
    isLoading.value = true
    try {
      const invoke = tauriInvoke()
      if (invoke) {
        licenseStatus.value = await invoke<LicenseStatus>('activate_license', { key })
      } else {
        licenseStatus.value = await apiFetch<LicenseStatus>('/license/browser/activate', {
          method: 'POST',
          body: JSON.stringify({ key, fingerprint: getBrowserFingerprint() })
        })
      }
      return licenseStatus.value
    } catch (error: any) {
      throw new Error(messageFromError(error))
    } finally {
      isLoading.value = false
    }
  }

  onMounted(() => {
    void refresh()
    const id = setInterval(() => void refresh(), 30000)
    onBeforeUnmount(() => clearInterval(id))
  })

  return {
    licenseStatus,
    isLoading,
    refresh,
    activate
  }
}
