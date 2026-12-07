<script setup lang="ts">
const route = useRoute()
const router = useRouter()
const { login } = useAuth()
const specimenReport = useAssetPath('/images/specimen-report.jpg')

const username = ref(route.query.role === 'admin' ? 'Admin' : '')
const password = ref('')
const errorMsg = ref('')
const loading = ref(false)

async function submit() {
  errorMsg.value = ''
  loading.value = true
  try {
    const u = await login(username.value.trim(), password.value)
    await router.push(u.role === 'admin' ? '/admin' : '/projects')
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="grid-2 auth-shell" style="align-items: stretch;">
    <div class="panel-well auth-dossier">
      <div class="section-kicker">Session Perimeter</div>
      <h2 class="split-heading" style="font-size: 2rem; margin-bottom: 0.75rem;">
        Isolated researcher &amp; clinical workspace
      </h2>
      <p style="color: var(--ink-muted); font-size: 0.92rem; margin-top: 0;">
        Sessions are scoped strictly to <code class="tabular">/oraraksha/</code> via <code class="tabular">HttpOnly</code> JWT cookies, keeping project FASTQ files, alignments, and PDF reports isolated per researcher.
      </p>
      <div class="editorial-frame" style="aspect-ratio: 4 / 3; margin-top: 1.25rem;">
        <img
          :src="specimenReport"
          alt="Laboratory specimen tray and archival report papers on warm alabaster surface"
          width="1200"
          height="900"
          loading="eager"
        >
      </div>
    </div>

    <div class="panel" style="display: flex; flex-direction: column; justify-content: center; padding: 2.2rem;">
      <div class="eyebrow" style="align-self: flex-start; margin-bottom: 0.9rem;">
        <SolarIcon name="lock-keyhole-linear" :size="14" />
        <span>Portal Access</span>
      </div>
      <h1 class="split-heading" style="font-size: 2.25rem; margin-bottom: 0.4rem;">Sign in to OraRaksha</h1>
      <p style="color: var(--ink-muted); font-size: 0.9rem; margin: 0 0 1.4rem;">
        Enter your researcher ID or administrator credentials.
      </p>

      <div v-if="errorMsg" class="banner banner-danger" role="alert">
        <SolarIcon name="danger-triangle-linear" :size="18" />
        <span>{{ errorMsg }}</span>
      </div>

      <form @submit.prevent="submit">
        <div style="margin-bottom: 1rem;">
          <label class="field-label" for="login-uid">User ID</label>
          <input id="login-uid" v-model="username" class="field-input" required autofocus>
        </div>
        <div style="margin-bottom: 1.35rem;">
          <label class="field-label" for="login-pw">Password</label>
          <input id="login-pw" v-model="password" type="password" class="field-input" required>
        </div>
        <button class="btn btn-primary" style="width: 100%;" :disabled="loading">
          <span>{{ loading ? 'Verifying session...' : 'Sign In' }}</span>
          <SolarIcon name="arrow-right-linear" :size="16" />
        </button>
      </form>

      <div style="margin-top: 1.25rem; padding-top: 1rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; font-size: 0.86rem;">
        <span style="color: var(--ink-muted);">New researcher?</span>
        <NuxtLink to="/register">Create account</NuxtLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.auth-shell {
  max-width: 980px;
  margin: 1.5rem auto;
}
.auth-dossier {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
</style>
