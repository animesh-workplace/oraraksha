<script setup lang="ts">
import { useLicenseStatus, type LicenseStatus } from '@/composables/useLicenseStatus'
import LicenseActivationModal from '@/components/LicenseActivationModal.vue'

const route = useRoute()
const colorMode = useColorMode()
const isDark = computed({
  get: () => colorMode.value === 'dark',
  set: (v: boolean) => {
    colorMode.preference = v ? 'dark' : 'light'
  },
})

// License status composable
const { licenseStatus, isLoading } = useLicenseStatus()
const config = useRuntimeConfig()
const openLicenseModal = ref(false)
const showAdminKeys = ref(false)

// Admin check only in web portal mode (not standalone/desktop)
if (!config.public.standaloneMode && !config.public.desktopMode) {
  apiFetch('/auth/me').then(u => { if (u.role === 'admin') showAdminKeys.value = true }).catch(() => {})
}

// Helper functions for license display
const licenseIcon = (s: LicenseStatus['state']) =>
  s === 'valid' ? 'i-lucide-shield-check' :
  s === 'offline' ? 'i-lucide-wifi-off' :
  s === 'exhausted' ? 'i-lucide-alert-triangle' :
  'i-lucide-shield-x'

const licenseBadgeClass = (s: LicenseStatus['state']) =>
  s === 'valid' ? 'text-emerald-600 dark:text-emerald-400' :
  s === 'offline' ? 'text-amber-600 dark:text-amber-400' :
  s === 'exhausted' ? 'text-orange-600 dark:text-orange-400' :
  'text-red-600 dark:text-red-400'

const licenseLabel = (s: LicenseStatus['state']) =>
  s === 'valid' ? 'Licensed' :
  s === 'offline' ? 'Offline' :
  s === 'exhausted' ? 'Exhausted' :
  'No Key'

const needsLicenseBanner = computed(() => ['none', 'exhausted', 'invalid'].includes(licenseStatus.value.state))

// Modal handlers
const activateAndClose = async (key: string) => {
  await useLicenseStatus().activate(key.trim())
  openLicenseModal.value = false
  key = ''
}

onMounted(() => {
  window.addEventListener('open-license-modal', () => {
    openLicenseModal.value = true
  })
})

onBeforeUnmount(() => {
  window.removeEventListener('open-license-modal', () => {
    openLicenseModal.value = true
  })
})
</script>

<template>
  <div class="min-h-screen bg-canvas-pattern text-slate-900 dark:text-slate-100 flex flex-col">
    <header class="sticky top-0 z-30 border-b border-slate-200/80 dark:border-slate-800/80 bg-white/85 dark:bg-slate-900/85 backdrop-blur-md">
      <div class="max-w-[1440px] mx-auto px-4 sm:px-6 h-15 flex items-center justify-between gap-4">
        <NuxtLink to="/" class="flex items-center gap-2.5 font-semibold tracking-tight text-slate-900 dark:text-white">
          <span class="inline-flex h-8 w-8 items-center justify-center rounded-[10px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-mono text-xs font-bold shadow-xs">
            OR
          </span>
          <span class="text-[15px] font-bold tracking-[-0.02em]">OraRaksha</span>
          <span class="rounded-[8px] bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 px-2 py-0.5 text-[11px] font-medium">
            Standalone
          </span>
        </NuxtLink>

        <nav class="flex items-center gap-1.5">
          <UButton v-if="licenseStatus.state !== 'none'" variant="ghost" color="neutral" size="sm" class="h-9 px-3 rounded-[10px] text-[12px] gap-1.5" :icon="licenseIcon(licenseStatus.state)" :class="licenseBadgeClass(licenseStatus.state)" btn-press-bounce>
            {{ licenseLabel(licenseStatus.state) }}
            <span v-if="licenseStatus.remaining !== null" class="rounded-full bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono">{{ licenseStatus.remaining }} left</span>
          </UButton>
          <UButton
            to="/"
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-circle-plus"
            class="h-9 px-3.5 rounded-[10px] text-[13px]"
            :class="route.path === '/' ? 'btn-primary-pro' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'"
            btn-press-bounce
          >
            New Analysis
          </UButton>
          <UButton
            to="/projects"
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-folder-kanban"
            class="h-9 px-3.5 rounded-[10px] text-[13px]"
            :class="route.path.startsWith('/projects') ? 'btn-primary-pro' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'"
            btn-press-bounce
          >
            My Analysis
          </UButton>
          <UButton v-if="showAdminKeys" to="/admin/keys" variant="ghost" color="neutral" size="sm" icon="i-lucide-key" class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro" btn-press-bounce>Admin Keys</UButton>
          <div class="h-5 w-px bg-slate-200 dark:bg-slate-800 mx-1" />
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            :icon="isDark ? 'i-lucide-sun' : 'i-lucide-moon'"
            :aria-label="isDark ? 'Switch to light mode' : 'Switch to dark mode'"
            class="h-9 w-9 justify-center rounded-[10px] btn-secondary-pro"
            @click="isDark = !isDark"
            btn-press-bounce
          />
        </nav>
      </div>
    </header>

    <!-- License activation banner -->
    <div v-if="needsLicenseBanner" class="fixed top-15 left-0 right-0 z-40 bg-amber-50 dark:bg-amber-950/30 border-b border-amber-200 dark:border-amber-800 px-4 py-2.5 animate-slide-down">
      <div class="max-w-[1440px] mx-auto flex items-center justify-between gap-4 text-sm">
        <span>{{ licenseStatus.message || 'Access key required to run analyses.' }}</span>
        <UButton size="sm" color="amber" variant="solid" @click="openLicenseModal = true" btn-press-bounce>Enter Access Key</UButton>
      </div>
    </div>

    <main class="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6">
      <slot />
    </main>

    <!-- License activation modal -->
    <Teleport to="body">
      <LicenseActivationModal v-model:open="openLicenseModal" />
    </Teleport>
  </div>
</template>
