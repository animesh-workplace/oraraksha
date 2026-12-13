<script setup lang="ts">
interface KeyRow {
  id: number
  label: string
  status: string
  expires_at: string | null
  max_analyses: number | null
  used_analyses: number
  max_activations: number
  activations: number
  created_at: string
  key?: string
}

const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase || '/oraraksha/api').replace(/\/+$/, '')
const token = ref('')
const username = ref('Admin')
const password = ref('')
const isAuthenticated = ref(false)
const loading = ref(false)
const error = ref('')
const notice = ref('')
const keys = ref<KeyRow[]>([])
const newKey = ref('')
const form = reactive({ label: '', days: '', maxAnalyses: '', maxActivations: '1' })

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (token.value) headers.set('Authorization', `Bearer ${token.value}`)
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const response = await fetch(`${apiBase}${path}`, { ...options, headers, credentials: 'include' })
  const contentType = response.headers.get('content-type') || ''
  const payload: any = contentType.includes('application/json') ? await response.json() : await response.text()
  if (!response.ok) {
    const detail = payload?.detail
    throw new Error(typeof detail === 'string' ? detail : detail?.message || `Request failed (${response.status})`)
  }
  return payload as T
}

async function loadKeys() {
  keys.value = await request<KeyRow[]>('/admin/keys')
}

async function signIn() {
  error.value = ''
  loading.value = true
  try {
    const result = await request<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: username.value, password: password.value }),
    })
    token.value = result.access_token
    localStorage.setItem('oraraksha_admin_bearer', token.value)
    password.value = ''
    await loadKeys()
    isAuthenticated.value = true
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
    token.value = ''
    localStorage.removeItem('oraraksha_admin_bearer')
  } finally {
    loading.value = false
  }
}

async function signOut() {
  token.value = ''
  isAuthenticated.value = false
  keys.value = []
  localStorage.removeItem('oraraksha_admin_bearer')
}

async function createKey() {
  error.value = ''
  notice.value = ''
  loading.value = true
  try {
    const result = await request<KeyRow>('/admin/keys', {
      method: 'POST',
      body: JSON.stringify({
        label: form.label,
        days: form.days ? Number(form.days) : null,
        max_analyses: form.maxAnalyses ? Number(form.maxAnalyses) : null,
        max_activations: Number(form.maxActivations) || 1,
      }),
    })
    newKey.value = result.key || ''
    form.label = ''
    form.days = ''
    form.maxAnalyses = ''
    form.maxActivations = '1'
    await loadKeys()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    loading.value = false
  }
}

async function keyAction(id: number, action: string, body?: object) {
  error.value = ''
  notice.value = ''
  try {
    await request(`/admin/keys/${id}/${action}`, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
    })
    notice.value = 'Access key updated.'
    await loadKeys()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  }
}

function extendKey(id: number) {
  const days = Number(window.prompt('Add validity days (leave blank for none)') || 0)
  const analyses = Number(window.prompt('Add analyses (leave blank for none)') || 0)
  if (days > 0 || analyses > 0) {
    void keyAction(id, 'extend', {
      add_days: days || null,
      add_analyses: analyses || null,
    })
  }
}

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleDateString() : 'No expiry'
}

async function copyKey() {
  await navigator.clipboard?.writeText(newKey.value)
  notice.value = 'Access key copied.'
}

onMounted(async () => {
  token.value = localStorage.getItem('oraraksha_admin_bearer') || ''
  if (!token.value) return
  try {
    await loadKeys()
    isAuthenticated.value = true
  } catch {
    token.value = ''
    localStorage.removeItem('oraraksha_admin_bearer')
  }
})
</script>

<template>
  <main class="admin-shell">
    <header class="topbar">
      <a class="brand" href="/oraraksha/" aria-label="OraRaksha main app">
        <span class="brand-mark">OR</span>
        <span>OraRaksha</span>
        <span class="brand-divider">/</span>
        <span class="brand-muted">Access key administration</span>
      </a>
      <button v-if="isAuthenticated" class="button button-quiet" @click="signOut">Sign out</button>
    </header>

    <section class="content">
      <div class="page-heading">
        <div>
          <p class="eyebrow">ADMINISTRATION</p>
          <h1>Access keys</h1>
          <p class="intro">Create and manage the keys used to activate OraRaksha desktop installations.</p>
        </div>
        <span v-if="isAuthenticated" class="secure-pill"><span /> Protected admin session</span>
      </div>

      <section v-if="!isAuthenticated" class="panel login-panel">
        <div class="panel-heading">
          <div class="icon-box">⌑</div>
          <div>
            <h2>Administrator sign in</h2>
            <p>Use the configured OraRaksha administrator account.</p>
          </div>
        </div>
        <form class="login-form" @submit.prevent="signIn">
          <label>Username<input v-model="username" autocomplete="username" required /></label>
          <label>Password<input v-model="password" type="password" autocomplete="current-password" required /></label>
          <button class="button button-primary" :disabled="loading">{{ loading ? 'Signing in…' : 'Sign in' }}</button>
        </form>
      </section>

      <template v-else>
        <section class="panel create-panel">
          <div class="panel-heading">
            <div class="icon-box">＋</div>
            <div>
              <h2>Create an access key</h2>
              <p>Set optional expiry and analysis limits. The key is shown once.</p>
            </div>
          </div>
          <form class="create-form" @submit.prevent="createKey">
            <label>Label<input v-model="form.label" placeholder="Lab, project, or owner" /></label>
            <label>Valid days<input v-model="form.days" type="number" min="1" placeholder="No expiry" /></label>
            <label>Analysis limit<input v-model="form.maxAnalyses" type="number" min="1" placeholder="Unlimited" /></label>
            <label>Activations<input v-model="form.maxActivations" type="number" min="1" required /></label>
            <button class="button button-primary" :disabled="loading">{{ loading ? 'Creating…' : 'Create key' }}</button>
          </form>
        </section>

        <div v-if="newKey" class="key-reveal">
          <div><strong>Copy this access key now</strong><p>It will not be shown again.</p></div>
          <code>{{ newKey }}</code>
          <button class="button button-quiet" @click="copyKey">Copy</button>
          <button class="dismiss" aria-label="Dismiss key" @click="newKey = ''">×</button>
        </div>

        <section class="panel keys-panel">
          <div class="keys-heading">
            <div><h2>Existing keys</h2><p>Review status, usage, expiry, and activation count.</p></div>
            <span class="count-pill">{{ keys.length }} {{ keys.length === 1 ? 'key' : 'keys' }}</span>
          </div>
          <p v-if="!keys.length" class="empty-state">No access keys have been created yet.</p>
          <div v-else class="table-scroll">
            <table>
              <thead><tr><th>Label</th><th>Status</th><th>Analyses</th><th>Expires</th><th>Activations</th><th>Actions</th></tr></thead>
              <tbody>
                <tr v-for="item in keys" :key="item.id">
                  <td><strong>{{ item.label || `Key #${item.id}` }}</strong><small>Created {{ formatDate(item.created_at) }}</small></td>
                  <td><span class="status-pill" :class="item.status">{{ item.status }}</span></td>
                  <td>{{ item.used_analyses }} / {{ item.max_analyses ?? '∞' }}</td>
                  <td>{{ formatDate(item.expires_at) }}</td>
                  <td>{{ item.activations }} / {{ item.max_activations }}</td>
                  <td class="actions">
                    <button @click="extendKey(item.id)">Extend</button>
                    <button @click="keyAction(item.id, 'reset-activations')">Reset activations</button>
                    <button v-if="item.status === 'active'" class="danger-action" @click="keyAction(item.id, 'revoke')">Revoke</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </template>

      <p v-if="error" class="feedback feedback-error" role="alert">{{ error }}</p>
      <p v-if="notice" class="feedback feedback-success" role="status">{{ notice }}</p>
    </section>
  </main>
</template>

<style scoped>
.admin-shell { min-height: 100vh; background: #f5f7fb; }
.topbar { height: 68px; display: flex; align-items: center; justify-content: space-between; padding: 0 clamp(20px, 5vw, 72px); background: #fff; border-bottom: 1px solid #e5eaf2; }
.brand { display: flex; align-items: center; gap: 10px; color: #172033; text-decoration: none; font-weight: 700; font-size: 14px; }
.brand-mark { width: 32px; height: 32px; display: grid; place-items: center; border-radius: 9px; background: #172033; color: #fff; font: 700 11px ui-monospace, monospace; }
.brand-divider, .brand-muted { color: #8590a2; font-weight: 500; }
.content { max-width: 1180px; margin: 0 auto; padding: 48px 24px 72px; }
.page-heading { display: flex; align-items: end; justify-content: space-between; gap: 24px; margin-bottom: 28px; }
.eyebrow { margin: 0 0 9px; color: #526a94; font-size: 10px; font-weight: 800; letter-spacing: .14em; }
h1 { margin: 0; color: #172033; font-size: clamp(27px, 4vw, 34px); letter-spacing: -.04em; }
.intro, .panel-heading p, .keys-heading p { margin: 7px 0 0; color: #778398; font-size: 13px; }
.secure-pill, .count-pill { display: inline-flex; align-items: center; gap: 8px; padding: 8px 11px; border: 1px solid #dcebe4; border-radius: 999px; color: #287452; background: #f2faf5; font-size: 11px; font-weight: 700; white-space: nowrap; }
.secure-pill span { width: 7px; height: 7px; border-radius: 50%; background: #2cb47b; }
.panel { border: 1px solid #e1e7f0; border-radius: 17px; background: #fff; box-shadow: 0 10px 30px -24px #20304e55; }
.login-panel { max-width: 500px; padding: 25px; }
.create-panel { padding: 24px; }
.panel-heading { display: flex; align-items: center; gap: 13px; margin-bottom: 22px; }
.icon-box { width: 38px; height: 38px; display: grid; place-items: center; border-radius: 11px; color: #3d5d9b; background: #eff4ff; font-size: 20px; }
h2 { margin: 0; color: #1c2940; font-size: 15px; }
.login-form { display: grid; gap: 15px; }
.create-form { display: grid; grid-template-columns: 1.5fr 1fr 1fr 1fr auto; align-items: end; gap: 12px; }
label { display: grid; gap: 7px; color: #536077; font-size: 11px; font-weight: 700; }
input { width: 100%; min-width: 0; height: 40px; padding: 0 11px; border: 1px solid #dce2ec; border-radius: 9px; outline: none; background: #fff; color: #172033; font-size: 13px; }
input:focus { border-color: #607bb0; box-shadow: 0 0 0 3px #607bb01a; }
.button { min-height: 39px; padding: 0 15px; border: 1px solid transparent; border-radius: 9px; font-size: 12px; font-weight: 700; }
.button:disabled { cursor: wait; opacity: .65; }
.button-primary { color: #fff; background: #172033; }
.button-primary:hover:not(:disabled) { background: #293955; }
.button-quiet { color: #566176; border-color: #dfe5ee; background: #fff; }
.key-reveal { position: relative; display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: 12px; margin: 16px 0; padding: 16px 46px 16px 18px; border: 1px solid #efd68b; border-radius: 13px; background: #fffbeb; }
.key-reveal strong { color: #73590f; font-size: 13px; }.key-reveal p { margin: 4px 0 0; color: #907b3c; font-size: 11px; }
.key-reveal code { padding: 9px 11px; border-radius: 7px; color: #26334b; background: #fff; font: 700 12px ui-monospace, monospace; user-select: all; }
.dismiss { position: absolute; top: 9px; right: 12px; border: 0; background: none; color: #907b3c; font-size: 22px; }
.keys-panel { margin-top: 17px; overflow: hidden; }
.keys-heading { display: flex; align-items: center; justify-content: space-between; padding: 20px 22px; border-bottom: 1px solid #e9edf3; }
.count-pill { color: #52617a; border-color: #e1e6ef; background: #f7f9fc; }
.table-scroll { overflow-x: auto; }
table { width: 100%; min-width: 800px; border-collapse: collapse; text-align: left; font-size: 12px; }
th { padding: 11px 14px; color: #7b879a; background: #f8f9fc; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; }
td { padding: 14px; color: #435067; border-top: 1px solid #edf0f5; white-space: nowrap; }
td:first-child { min-width: 150px; white-space: normal; }td strong { color: #26334b; }td small { display: block; margin-top: 4px; color: #909bad; font-size: 10px; }
.status-pill { display: inline-block; padding: 4px 8px; border-radius: 99px; background: #f1f3f6; color: #687487; font-size: 10px; font-weight: 700; text-transform: capitalize; }.status-pill.active { color: #27744e; background: #e7f7ee; }.status-pill.revoked { color: #a83e49; background: #fff0f0; }
.actions { display: flex; gap: 11px; }.actions button { padding: 0; border: 0; color: #526a94; background: transparent; font-size: 11px; font-weight: 650; }.actions button:hover { text-decoration: underline; }.actions .danger-action { color: #ba4852; }
.empty-state { padding: 28px 22px; color: #8792a4; font-size: 13px; text-align: center; }
.feedback { margin: 16px 0 0; padding: 12px 14px; border-radius: 10px; font-size: 12px; }.feedback-error { color: #a43d47; background: #fff0f0; }.feedback-success { color: #287452; background: #effaf3; }
@media (max-width: 900px) { .create-form { grid-template-columns: repeat(2, minmax(0, 1fr)); }.create-form .button { grid-column: span 2; } }
@media (max-width: 600px) { .topbar { height: 60px; padding: 0 16px; }.brand-muted, .brand-divider { display: none; }.content { padding: 32px 15px 48px; }.page-heading { align-items: start; flex-direction: column; }.login-panel, .create-panel { padding: 19px; }.key-reveal { grid-template-columns: 1fr auto; }.key-reveal code { grid-column: 1 / -1; grid-row: 2; overflow-x: auto; }.create-form { grid-template-columns: 1fr; }.create-form .button { grid-column: auto; } }
</style>
