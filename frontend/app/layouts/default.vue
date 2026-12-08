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
          <UButton
            to="/"
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-circle-plus"
            class="h-9 px-3.5 rounded-[10px] text-[13px]"
            :class="route.path === '/' ? 'btn-primary-pro' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'"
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
          />
        </nav>
      </div>
    </header>

    <main class="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6">
      <slot />
    </main>
  </div>
</template>
