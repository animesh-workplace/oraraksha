export interface LicenseStatus {
  state: 'none' | 'valid' | 'offline' | 'exhausted' | 'invalid'
  remaining: number | null
  expires_at: string | null
  label: string
  message: string
}

export function useLicenseStatus() {
  const licenseStatus = ref<LicenseStatus>({
    state: 'none',
    remaining: null,
    expires_at: null,
    label: '',
    message: 'Checking license…'
  })
  const isLoading = ref(false)

  async function refresh() {
    if (!import.meta.client || !(window as any).__TAURI__?.core?.invoke) return
    isLoading.value = true
    try {
      const status = await (window as any).__TAURI__.core.invoke('license_status') as LicenseStatus
      licenseStatus.value = status
    } catch (e: any) {
      licenseStatus.value = {
        state: 'invalid',
        remaining: null,
        expires_at: null,
        label: '',
        message: String(e?.message || e)
      }
    } finally {
      isLoading.value = false
    }
  }

  async function activate(key: string) {
    if (!import.meta.client || !(window as any).__TAURI__?.core?.invoke) {
      throw new Error('Tauri not available')
    }
    isLoading.value = true
    try {
      const status = await (window as any).__TAURI__.core.invoke('activate_license', { key }) as LicenseStatus
      licenseStatus.value = status
      return status
    } finally {
      isLoading.value = false
    }
  }

  onMounted(() => {
    refresh()
    const id = setInterval(refresh, 30000)
    onBeforeUnmount(() => clearInterval(id))
  })

  return {
    licenseStatus,
    isLoading,
    refresh,
    activate
  }
}
