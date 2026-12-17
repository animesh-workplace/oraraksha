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
  s === 'invalid' ? 'Invalid Key' :
  'No Key'

const licenseTooltip = computed(() => {
  const s = licenseStatus.value
  const parts = [s.label || licenseLabel(s.state)]
  if (s.remaining !== null) parts.push(`${s.remaining} analyses left`)
  if (s.expires_at) parts.push(`expires ${new Date(s.expires_at).toLocaleDateString()}`)
  if (s.message && s.state !== 'valid') parts.push(s.message)
  return parts.join(' · ')
})

const needsLicenseBanner = computed(() =>
  config.public.desktopMode && ['none', 'exhausted', 'invalid'].includes(licenseStatus.value.state),
)

const openModal = () => {
  openLicenseModal.value = true
}

onMounted(() => {
  window.addEventListener('open-license-modal', openModal)
})

onBeforeUnmount(() => {
  window.removeEventListener('open-license-modal', openModal)
})
</script>

<template>
  <div class="min-h-screen bg-canvas-pattern text-slate-900 dark:text-slate-100 flex flex-col">
    <header class="sticky top-0 z-30 border-b border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-slate-900">
      <div class="max-w-[1440px] mx-auto px-4 sm:px-6 h-15 flex items-center justify-between gap-4">
        <NuxtLink to="/" class="flex items-center gap-2.5 font-semibold tracking-tight text-slate-900 dark:text-white">
          <img
            :src="`${config.app.baseURL.replace(/\/$/, '')}/logo.png`"
            alt="OraRaksha"
            class="h-8 w-8 rounded-[10px] object-contain shadow-xs"
          />
          <span class="text-[15px] font-bold tracking-[-0.02em]">OraRaksha</span>
          <span class="rounded-[8px] bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 px-2 py-0.5 text-[11px] font-medium">
            Standalone
          </span>
          <span
            class="pro-badge relative overflow-hidden inline-flex items-center gap-1 rounded-[8px] bg-gradient-to-r from-amber-500 via-yellow-400 to-amber-500 text-amber-950 border border-amber-300/90 px-2 py-0.5 text-[10px] font-extrabold tracking-[0.08em] uppercase shadow-[0_1px_8px_rgba(245,158,11,0.45)] select-none"
            title="High-speed local VFS cache enabled"
          >
            <UIcon name="i-lucide-sparkles" class="h-3 w-3 text-amber-900" />
            PRO
          </span>
          <span
            v-if="config.public.appVersion"
            class="rounded-[8px] bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 border border-slate-200/80 dark:border-slate-700 px-2 py-0.5 font-mono text-[11px] font-medium"
          >
            {{ config.public.appVersion }}
          </span>
        </NuxtLink>

        <nav class="flex items-center gap-1.5">
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            class="h-9 px-3 rounded-[10px] text-[12px] gap-1.5"
            :icon="licenseIcon(licenseStatus.state)"
            :class="licenseBadgeClass(licenseStatus.state)"
            :title="licenseTooltip"
            :loading="isLoading"
            @click="openLicenseModal = true"
            btn-press-bounce
          >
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
    <div v-if="needsLicenseBanner" class="relative z-20 w-full bg-amber-50 dark:bg-amber-950 border-b border-amber-200 dark:border-amber-800 px-4 py-2.5 animate-slide-down">
      <div class="max-w-[1440px] mx-auto flex items-center justify-between gap-4 text-sm">
        <span>{{ licenseStatus.message || 'Access key required to run analyses.' }}</span>
        <UButton size="sm" color="amber" variant="solid" @click="openLicenseModal = true" btn-press-bounce>Enter Access Key</UButton>
      </div>
    </div>

    <main class="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6">
      <slot />
    </main>

    <footer class="border-t border-slate-200/80 dark:border-slate-800/80 bg-white/80 dark:bg-slate-900/80 backdrop-blur-xs">
      <div class="max-w-[1440px] mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-4 text-xs text-slate-500 dark:text-slate-400">
        <span>OraRaksha &middot; Developed in collaboration between BRIC-NIBMG &amp; Premas Life Sciences</span>
        <div class="flex items-center gap-4">
          <div class="rounded-lg bg-white px-2.5 py-1 border border-slate-200/80 shadow-2xs flex items-center">
            <img
              :src="`${config.app.baseURL.replace(/\/$/, '')}/logo-nibmg.png`"
              alt="BRIC-NIBMG"
              class="h-7 w-auto object-contain"
            />
          </div>
          <div class="rounded-lg bg-white px-2.5 py-1 border border-slate-200/80 shadow-2xs flex items-center">
            <img
              :src="`${config.app.baseURL.replace(/\/$/, '')}/logo-premas.png`"
              alt="Premas Life Sciences"
              class="h-7 w-auto object-contain"
            />
          </div>
        </div>
      </div>
    </footer>

    <!-- License activation modal -->
    <Teleport to="body">
      <LicenseActivationModal v-model:open="openLicenseModal" />
    </Teleport>
  </div>
</template>

<style scoped>
.pro-badge::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(
    110deg,
    transparent 25%,
    rgba(255, 255, 255, 0.65) 50%,
    transparent 75%
  );
  transform: translateX(-120%);
  animation: pro-shine 3.6s ease-in-out infinite;
  pointer-events: none;
}

@keyframes pro-shine {
  0%, 60% {
    transform: translateX(-120%);
  }
  100% {
    transform: translateX(120%);
  }
}
</style>
