<script setup lang="ts">
const route = useRoute()
const colorMode = useColorMode()
const isDark = computed({
  get: () => colorMode.value === 'dark',
  set: (v: boolean) => {
    colorMode.preference = v ? 'dark' : 'light'
  },
})
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100 flex flex-col">
    <header class="sticky top-0 z-30 border-b border-slate-200/80 dark:border-slate-800 bg-white/85 dark:bg-slate-900/85 backdrop-blur">
      <div class="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
        <NuxtLink to="/" class="flex items-center gap-2.5 font-semibold tracking-tight text-slate-900 dark:text-white">
          <span class="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-teal-600 text-white font-mono text-sm font-bold">
            OR
          </span>
          <span>OraRaksha</span>
          <UBadge color="primary" variant="subtle" size="xs">Standalone</UBadge>
        </NuxtLink>

        <nav class="flex items-center gap-1.5">
          <UButton
            to="/"
            :variant="route.path === '/' ? 'soft' : 'ghost'"
            :color="route.path === '/' ? 'primary' : 'neutral'"
            size="sm"
            icon="i-lucide-circle-plus"
          >
            New Analysis
          </UButton>
          <UButton
            to="/projects"
            :variant="route.path.startsWith('/projects') ? 'soft' : 'ghost'"
            :color="route.path.startsWith('/projects') ? 'primary' : 'neutral'"
            size="sm"
            icon="i-lucide-folder-kanban"
          >
            Analyses
          </UButton>
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            :icon="isDark ? 'i-lucide-sun' : 'i-lucide-moon'"
            :aria-label="isDark ? 'Switch to light mode' : 'Switch to dark mode'"
            @click="isDark = !isDark"
          />
        </nav>
      </div>
    </header>

    <main class="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">
      <slot />
    </main>
  </div>
</template>
