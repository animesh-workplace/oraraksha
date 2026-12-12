<script setup lang="ts">
useSeoMeta({ title: "Access keys — OraRaksha admin", robots: "noindex" });

interface KeyRow {
  id: number; label: string; status: string; expires_at: string | null;
  max_analyses: number | null; used_analyses: number; max_activations: number;
  activations: number; created_at: string; key?: string;
}

const authed = ref(false);
const username = ref("Admin");
const password = ref("");
const error = ref("");
const keys = ref<KeyRow[]>([]);
const newKey = ref<string | null>(null);
const form = reactive({ label: "", days: "" as string, max_analyses: "" as string, max_activations: 1 });

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

async function load() {
  keys.value = await apiFetch<KeyRow[]>("/admin/keys");
}

async function login() {
  error.value = "";
  try {
    const r = await apiFetch<{ access_token: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username: username.value, password: password.value }),
    });
    localStorage.setItem("oraraksha_bearer", r.access_token);
    password.value = "";
    await load();
    authed.value = true;
  } catch (e) {
    error.value = errText(e);
  }
}

async function create() {
  error.value = "";
  try {
    const r = await apiFetch<KeyRow>("/admin/keys", {
      method: "POST",
      body: JSON.stringify({
        label: form.label,
        days: form.days ? Number(form.days) : null,
        max_analyses: form.max_analyses ? Number(form.max_analyses) : null,
        max_activations: Number(form.max_activations) || 1,
      }),
    });
    newKey.value = r.key ?? null;
    form.label = ""; form.days = ""; form.max_analyses = "";
    await load();
  } catch (e) {
    error.value = errText(e);
  }
}

async function act(id: number, action: string, body?: object) {
  error.value = "";
  try {
    await apiFetch(`/admin/keys/${id}/${action}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
    await load();
  } catch (e) {
    error.value = errText(e);
  }
}

const extend = (id: number) => {
  const d = Number(prompt("Add days (blank = none)") || 0);
  const a = Number(prompt("Add analyses (blank = none)") || 0);
  if (d || a) act(id, "extend", { add_days: d || null, add_analyses: a || null });
};
const fmt = (s: string | null) => (s ? new Date(s).toLocaleDateString() : "Never");

onMounted(async () => {
  if (localStorage.getItem("oraraksha_bearer")) {
    try { await load(); authed.value = true; } catch { localStorage.removeItem("oraraksha_bearer"); }
  }
});
</script>

<template>
  <div class="max-w-5xl mx-auto p-6 space-y-6">
    <h1 class="text-xl font-bold">Access keys</h1>
    <p v-if="error" class="text-red-600 text-sm">{{ error }}</p>

    <form v-if="!authed" class="space-y-3 max-w-sm" @submit.prevent="login">
      <input v-model="username" class="border rounded px-3 py-2 w-full" placeholder="Admin username" />
      <input v-model="password" type="password" class="border rounded px-3 py-2 w-full" placeholder="Password" />
      <button class="rounded bg-slate-900 text-white px-4 py-2">Sign in</button>
    </form>

    <template v-else>
      <form class="grid grid-cols-2 md:grid-cols-5 gap-2 items-end" @submit.prevent="create">
        <input v-model="form.label" class="border rounded px-3 py-2" placeholder="Label / owner" />
        <input v-model="form.days" type="number" min="1" class="border rounded px-3 py-2" placeholder="Valid days (blank = ∞)" />
        <input v-model="form.max_analyses" type="number" min="1" class="border rounded px-3 py-2" placeholder="Max analyses (blank = ∞)" />
        <input v-model.number="form.max_activations" type="number" min="1" class="border rounded px-3 py-2" placeholder="Machines" />
        <button class="rounded bg-slate-900 text-white px-4 py-2">Create key</button>
      </form>

      <div v-if="newKey" class="rounded border border-amber-400 bg-amber-50 text-amber-900 p-3 text-sm">
        Copy this key now. It will not be shown again:
        <code class="font-mono font-bold select-all ml-2">{{ newKey }}</code>
        <button class="ml-3 underline" @click="newKey = null">dismiss</button>
      </div>

      <table class="w-full text-sm border">
        <thead class="bg-slate-100 text-left">
          <tr><th class="p-2">Label</th><th>Status</th><th>Used / Max</th><th>Expires</th><th>Machines</th><th /></tr>
        </thead>
        <tbody>
          <tr v-for="k in keys" :key="k.id" class="border-t">
            <td class="p-2">{{ k.label || `#${k.id}` }}</td>
            <td>{{ k.status }}</td>
            <td>{{ k.used_analyses }} / {{ k.max_analyses ?? "∞" }}</td>
            <td>{{ fmt(k.expires_at) }}</td>
            <td>{{ k.activations }} / {{ k.max_activations }}</td>
            <td class="space-x-2 text-right p-2">
              <button class="underline" @click="extend(k.id)">Extend</button>
              <button class="underline" @click="act(k.id, 'reset-activations')">Reset machines</button>
              <button v-if="k.status === 'active'" class="underline text-red-600" @click="act(k.id, 'revoke')">Revoke</button>
            </td>
          </tr>
        </tbody>
      </table>
    </template>
  </div>
</template>
