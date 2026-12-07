<script setup lang="ts">
const { user, logout, refreshUser } = useAuth()
const router = useRouter()
const route = useRoute()
const config = useRuntimeConfig()

const customServerUrl = ref('')
const showServerBar = ref(false)
let destroyScroll: (() => void) | null = null

onMounted(async () => {
  destroyScroll = initSmoothScroll()
  await refreshUser()
  if (config.public.desktopMode) {
    customServerUrl.value = localStorage.getItem('oraraksha_api_base') || 'http://127.0.0.1:8004/api'
  }
})

watch(
  () => route.fullPath,
  () => {
    refreshScrollTriggers()
  },
)

onBeforeUnmount(() => {
  destroyScroll?.()
  destroyScroll = null
})

function saveServerUrl() {
  if (import.meta.client) {
    localStorage.setItem('oraraksha_api_base', customServerUrl.value.trim())
    showServerBar.value = false
    window.location.reload()
  }
}

async function handleLogout() {
  await logout()
  await router.push('/')
}
</script>

<template>
  <div class="app-shell">
    <a class="skip-link" href="#main-content">Skip to main content</a>

    <header class="top-nav">
      <div class="nav-wrap">
        <NuxtLink class="brand-link" :to="user ? (user.role === 'admin' ? '/admin' : '/projects') : '/'">
          <span class="brand-emblem">
            <SolarIcon name="dna-linear" :size="20" />
          </span>
          <span>
            <span class="brand-word">OraRaksha</span><br>
            <span class="brand-tag">Targeted Genomics Observatory</span>
          </span>
        </NuxtLink>

        <nav class="nav-links" aria-label="Primary navigation">
          <NuxtLink class="nav-item" to="/">
            <SolarIcon name="layers-linear" :size="16" />
            <span>Overview</span>
          </NuxtLink>

          <NuxtLink v-if="user && user.role !== 'admin'" class="nav-item" to="/projects">
            <SolarIcon name="folder-2-linear" :size="16" />
            <span>Projects</span>
          </NuxtLink>

          <NuxtLink v-if="user && user.role === 'admin'" class="nav-item" to="/admin">
            <SolarIcon name="shield-user-linear" :size="16" />
            <span>Admin Console</span>
          </NuxtLink>

          <button
            v-if="config.public.desktopMode"
            type="button"
            class="nav-item"
            @click="showServerBar = !showServerBar"
          >
            <SolarIcon name="server-2-linear" :size="16" />
            <span>Server</span>
          </button>

          <template v-if="user">
            <span class="pill pill-teal">
              <SolarIcon name="user-rounded-linear" :size="14" />
              <span>{{ user.username }}</span>
            </span>
            <button type="button" class="nav-item" @click="handleLogout">
              <SolarIcon name="logout-2-linear" :size="16" />
              <span>Log out</span>
            </button>
          </template>
          <template v-else>
            <NuxtLink class="nav-item" to="/login">
              <SolarIcon name="lock-keyhole-linear" :size="16" />
              <span>Sign in</span>
            </NuxtLink>
            <NuxtLink class="btn btn-primary btn-sm" to="/register">
              <span>Register</span>
              <SolarIcon name="arrow-right-linear" :size="15" />
            </NuxtLink>
          </template>
        </nav>
      </div>
    </header>

    <main id="main-content" class="main-wrap">
      <div v-if="showServerBar && config.public.desktopMode" class="panel" style="margin-bottom: 1.25rem;">
        <label class="field-label" for="srv-url">Desktop Compute Server URL (Local Sidecar or Remote Linux FastAPI)</label>
        <div style="display: flex; gap: 0.6rem; flex-wrap: wrap;">
          <input id="srv-url" v-model="customServerUrl" class="field-input" style="flex: 1; min-width: 240px;" placeholder="http://127.0.0.1:8004/api">
          <button type="button" class="btn btn-teal" @click="saveServerUrl">Apply Endpoint</button>
        </div>
      </div>
      <slot />
    </main>

    <footer class="site-footer">
      <div class="footer-wrap">
        <div>
          <strong style="color: var(--ink);">OraRaksha v2</strong> &middot; BRIC-NIBMG Research Portals &middot; Targeted Sequencing Somatic &amp; Germline Analysis
        </div>
        <div class="tabular" style="font-size: 0.76rem;">
          Snakemake 8+ &middot; Pixi &middot; FastAPI &middot; Nuxt 4 &middot; GRCh38.p14
        </div>
      </div>
    </footer>
  </div>
</template>
