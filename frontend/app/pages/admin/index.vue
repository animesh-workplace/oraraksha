<script setup lang="ts">
interface AdminUserRow {
  id: number
  username: string
  role: string
  is_active: boolean
  created_at: string
  project_count: number
  active_jobs: number
}

interface AdminLogRow {
  project_id: number
  project_name: string
  username: string
  analysis_mode: string
  status: string
  created_at: string
  size_kb: number
}

const users = ref<AdminUserRow[]>([])
const logs = ref<AdminLogRow[]>([])
const errorMsg = ref('')
const activeLogText = ref('')
const activeLogProject = ref<string>('')
const apiBase = useApiBase()

const totalActiveJobs = computed(() => users.value.reduce((acc, u) => acc + u.active_jobs, 0))
const totalProjects = computed(() => users.value.reduce((acc, u) => acc + u.project_count, 0))

async function loadAll() {
  errorMsg.value = ''
  try {
    const [u, l] = await Promise.all([
      apiFetch<AdminUserRow[]>('/admin/users'),
      apiFetch<AdminLogRow[]>('/admin/logs'),
    ])
    users.value = u
    logs.value = l
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  }
}

async function toggleActive(uid: number) {
  await apiFetch(`/admin/users/${uid}/toggle-active`, { method: 'POST' })
  await loadAll()
}

async function deleteUser(uid: number, uname: string) {
  if (!confirm(`Delete researcher ${uname} and all their project files?`)) return
  await apiFetch(`/admin/users/${uid}`, { method: 'DELETE' })
  await loadAll()
}

async function inspectLog(row: AdminLogRow) {
  activeLogProject.value = `${row.project_name} (${row.username})`
  activeLogText.value = await apiFetch<string>(`/admin/projects/${row.project_id}/log`)
}

onMounted(loadAll)
</script>

<template>
  <div>
    <div style="display: flex; justify-content: space-between; align-items: flex-end; gap: 1rem; flex-wrap: wrap; margin-bottom: 1.5rem;">
      <div>
        <div class="section-kicker">Operations Console</div>
        <h1 class="split-heading" style="font-size: 2.35rem;">Administrator Observatory</h1>
      </div>
      <button type="button" class="btn btn-outline btn-sm" @click="loadAll">
        <SolarIcon name="refresh-linear" :size="15" />
        <span>Refresh Telemetry</span>
      </button>
    </div>

    <div v-if="errorMsg" class="banner banner-danger" role="alert">
      <SolarIcon name="danger-triangle-linear" :size="18" />
      <span>{{ errorMsg }}</span>
    </div>

    <div class="grid-3" style="margin-bottom: 1.25rem;">
      <div class="panel">
        <div class="section-kicker">Registered Researchers</div>
        <div class="tabular" style="font-size: 1.75rem; font-weight: 600;">{{ users.length }}</div>
      </div>
      <div class="panel">
        <div class="section-kicker">Total Projects</div>
        <div class="tabular" style="font-size: 1.75rem; font-weight: 600;">{{ totalProjects }}</div>
      </div>
      <div class="panel">
        <div class="section-kicker">Running / Queued Jobs</div>
        <div class="tabular" style="font-size: 1.75rem; font-weight: 600; color: var(--teal);">{{ totalActiveJobs }}</div>
      </div>
    </div>

    <div class="panel" style="margin-bottom: 1.25rem;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.9rem;">
        <h2 style="margin: 0; font-size: 1.05rem;">Researcher Accounts</h2>
        <span class="pill">{{ users.length }} accounts</span>
      </div>
      <div style="overflow-x: auto;">
        <table class="data-table">
          <thead>
            <tr><th>Researcher</th><th>Status</th><th>Projects</th><th>Active Jobs</th><th>Actions</th></tr>
          </thead>
          <tbody>
            <tr v-for="u in users" :key="u.id">
              <td><strong>{{ u.username }}</strong></td>
              <td>
                <span class="pill" :class="u.is_active ? 'pill-success' : 'pill-warn'">
                  {{ u.is_active ? 'Active' : 'Pending Approval' }}
                </span>
              </td>
              <td class="tabular">{{ u.project_count }}</td>
              <td class="tabular">{{ u.active_jobs }}</td>
              <td>
                <div style="display: flex; gap: 0.45rem;">
                  <button type="button" class="btn btn-outline btn-sm" @click="toggleActive(u.id)">
                    {{ u.is_active ? 'Suspend' : 'Approve' }}
                  </button>
                  <button type="button" class="btn btn-danger btn-sm" :disabled="u.active_jobs > 0" @click="deleteUser(u.id, u.username)">
                    <SolarIcon name="trash-bin-minimalistic-linear" :size="14" />
                    <span>Delete</span>
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!users.length">
              <td colspan="5" style="color: var(--ink-muted); text-align: center; padding: 1.5rem;">No researchers have registered yet.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.9rem;">
        <h2 style="margin: 0; font-size: 1.05rem;">Pipeline Execution Logs</h2>
        <span class="pill">{{ logs.length }} runs</span>
      </div>
      <div style="overflow-x: auto;">
        <table class="data-table">
          <thead>
            <tr><th>Project</th><th>Researcher</th><th>Mode</th><th>Status</th><th>Size</th><th>Inspect</th></tr>
          </thead>
          <tbody>
            <tr v-for="l in logs" :key="l.project_id">
              <td><strong>{{ l.project_name }}</strong></td>
              <td>{{ l.username }}</td>
              <td class="tabular">{{ l.analysis_mode }}</td>
              <td><span class="pill">{{ l.status }}</span></td>
              <td class="tabular">{{ l.size_kb }} KB</td>
              <td>
                <div style="display: flex; gap: 0.45rem;">
                  <button type="button" class="btn btn-outline btn-sm" @click="inspectLog(l)">
                    <SolarIcon name="eye-linear" :size="14" />
                    <span>Tail</span>
                  </button>
                  <a class="btn btn-primary btn-sm" :href="`${apiBase}/admin/projects/${l.project_id}/log?download=1`">
                    <SolarIcon name="download-minimalistic-linear" :size="14" />
                    <span>Download</span>
                  </a>
                </div>
              </td>
            </tr>
            <tr v-if="!logs.length">
              <td colspan="6" style="color: var(--ink-muted); text-align: center; padding: 1.5rem;">No pipeline logs recorded yet.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="activeLogText" style="margin-top: 1.15rem;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.45rem;">
          <strong style="font-size: 0.88rem;">Log Preview — {{ activeLogProject }}</strong>
          <button type="button" class="btn btn-outline btn-sm" @click="activeLogText = ''">Close</button>
        </div>
        <pre class="terminal-log">{{ activeLogText }}</pre>
      </div>
    </div>
  </div>
</template>
