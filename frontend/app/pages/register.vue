<script setup lang="ts">
const router = useRouter()
const { register } = useAuth()
const heroFlowcell = useAssetPath('/images/hero-flowcell.jpg')

const username = ref('')
const password = ref('')
const password2 = ref('')
const errorMsg = ref('')
const infoMsg = ref('')
const loading = ref(false)

const usernameValid = computed(() => /^[A-Za-z0-9_.-]{3,40}$/.test(username.value))
const passwordsMatch = computed(() => password.value.length >= 6 && password.value === password2.value)

async function submit() {
  errorMsg.value = ''
  infoMsg.value = ''
  if (!passwordsMatch.value) {
    errorMsg.value = 'Passwords must be at least 6 characters and match.'
    return
  }
  loading.value = true
  try {
    const user = await register(username.value.trim(), password.value)
    if (!user.is_active) {
      infoMsg.value = 'Account created. An administrator must activate it before your first sign-in.'
    } else {
      await router.push('/login')
    }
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
      <div class="section-kicker">Researcher Onboarding</div>
      <h2 class="split-heading" style="font-size: 2rem; margin-bottom: 0.75rem;">
        Dedicated workspace for your cohort FASTQ runs
      </h2>
      <p style="color: var(--ink-muted); font-size: 0.92rem; margin-top: 0;">
        Each registered user receives an isolated project directory on the compute cluster with resumable 25 MB upload staging and live Snakemake tracking.
      </p>
      <div class="editorial-frame" style="aspect-ratio: 4 / 3; margin-top: 1.25rem;">
        <img
          :src="heroFlowcell"
          alt="Glass sequencing flowcell resting across dark aluminum and warm alabaster stone"
          width="1200"
          height="900"
          loading="eager"
        >
      </div>
    </div>

    <div class="panel" style="display: flex; flex-direction: column; justify-content: center; padding: 2.2rem;">
      <div class="eyebrow" style="align-self: flex-start; margin-bottom: 0.9rem;">
        <SolarIcon name="user-rounded-linear" :size="14" />
        <span>New Account</span>
      </div>
      <h1 class="split-heading" style="font-size: 2.25rem; margin-bottom: 0.4rem;">Researcher registration</h1>
      <p style="color: var(--ink-muted); font-size: 0.9rem; margin: 0 0 1.4rem;">
        User IDs accept 3–40 letters, digits, dots, dashes, or underscores.
      </p>

      <div v-if="errorMsg" class="banner banner-danger" role="alert">
        <SolarIcon name="danger-triangle-linear" :size="18" />
        <span>{{ errorMsg }}</span>
      </div>
      <div v-if="infoMsg" class="banner banner-success" role="status">
        <SolarIcon name="check-circle-linear" :size="18" />
        <span>{{ infoMsg }}</span>
      </div>

      <form @submit.prevent="submit">
        <div style="margin-bottom: 1rem;">
          <div style="display: flex; justify-content: space-between; align-items: baseline;">
            <label class="field-label" for="reg-uid">User ID</label>
            <span v-if="username" class="tabular" style="font-size: 0.74rem;" :style="{ color: usernameValid ? 'var(--success)' : 'var(--danger)' }">
              {{ usernameValid ? 'Format OK' : '3-40 valid chars' }}
            </span>
          </div>
          <input id="reg-uid" v-model="username" class="field-input" pattern="[A-Za-z0-9_.\-]{3,40}" required>
        </div>
        <div style="margin-bottom: 1rem;">
          <label class="field-label" for="reg-pw1">Password (minimum 6 characters)</label>
          <input id="reg-pw1" v-model="password" type="password" class="field-input" minlength="6" required>
        </div>
        <div style="margin-bottom: 1.35rem;">
          <div style="display: flex; justify-content: space-between; align-items: baseline;">
            <label class="field-label" for="reg-pw2">Confirm password</label>
            <span v-if="password2" class="tabular" style="font-size: 0.74rem;" :style="{ color: passwordsMatch ? 'var(--success)' : 'var(--danger)' }">
              {{ passwordsMatch ? 'Matched' : 'Mismatch' }}
            </span>
          </div>
          <input id="reg-pw2" v-model="password2" type="password" class="field-input" minlength="6" required>
        </div>
        <button class="btn btn-teal" style="width: 100%;" :disabled="loading">
          <span>{{ loading ? 'Creating account...' : 'Create Researcher Account' }}</span>
          <SolarIcon name="arrow-right-linear" :size="16" />
        </button>
      </form>

      <div style="margin-top: 1.25rem; padding-top: 1rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; font-size: 0.86rem;">
        <span style="color: var(--ink-muted);">Already registered?</span>
        <NuxtLink to="/login">Sign in</NuxtLink>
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
