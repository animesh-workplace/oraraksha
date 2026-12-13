# License UI + UX Overhaul Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Overhaul the OraRaksha frontend with: (1) license status composable + header badge + global banner + `/admin/keys` nav link (web portal mode, admin only), (2) license activation modal on index page when starting without a valid key, (3) stepper-based no-scroll upload flow on index page, (4) press/bounce button utility class, (5) FilePreviewModal at 60vw with blurred backdrop, (6) unified node-click side panel on results page showing stage files with in-panel file viewing.

**Architecture:** The plan follows the existing Nuxt 4 + Nuxt UI v4 + Tailwind CSS architecture. License state flows from Tauri commands (`license_status`, `activate_license`) via a new composable `useLicenseStatus` that provides reactive state, periodic refresh, and activation. The stepper replaces the current three-card vertical layout on `index.vue` with a horizontal step indicator and single-step-at-a-time views. The results page side panel replaces the current left-column file list + modal pattern with a persistent right-side panel that shows files for the selected workflow node and renders previews inline. All changes are scoped to existing files with minimal new components.

**Tech Stack:** Nuxt 4, Nuxt UI v4, Tailwind CSS, Vue 3 Composition API, TypeScript, Tauri v2 (desktop), Lexend Deca / JetBrains Mono fonts.

**Spec:** User request carried from pre-compaction: "can we modify the ui to have no scroll but stepper sort of thing… make it 60vw and blur the background… the user clicks on the workflow box and the sidepanel opens with all the files and onces clicking on them it opens the files, in the same side panel. make a plan and then execute it"

## Global Constraints

- MANDATORY RELEASE RULE: Always explain all changes clearly to the user and verify desktop builds locally BEFORE pushing anything to GitHub. Never push unannounced.
- Design tokens in `main.css` must be used: `pastel-card-*`, `card-lift`, `btn-primary-pro`, `btn-secondary-pro`, `bg-canvas-pattern`, `bg-figma-dots`.
- No new external dependencies beyond what's in `package.json`.
- Desktop mode detection via `config.public.desktopMode` (build-time env `NUXT_PUBLIC_DESKTOP_MODE`).
- Web portal mode detection via `config.public.standaloneMode === false` (i.e., not standalone) + `/auth/me` role check for admin.
- License API: Tauri `license_status()` → `LicenseStatus { state, remaining, expires_at, label, message }`, Tauri `activate_license(key: String)` → `LicenseStatus`.
- Press/bounce animation must be CSS-only (no JS), work on all button types.
- FilePreviewModal width change: `w-[92vw] max-w-[92vw]` → `w-[60vw] max-w-[60vw]` + `backdrop-blur-md` on overlay.
- Side panel on results page: 60vw, blurred backdrop, persistent while viewing files, shows files for selected workflow node, clicking a file renders preview in same panel.

## Review Focus

1. **License state race on app start** — Tauri `license_status` may return `"none"` before backend license file is written; composable must handle initial load + refresh interval without flicker.
2. **Web portal admin detection** — `/auth/me` may 401/403 in standalone mode; nav link must only render when `!standaloneMode && role === "admin"` without throwing.
3. **Stepper keyboard accessibility** — Arrow keys, Enter, Tab must navigate steps; screen readers must announce step changes.
4. **Side panel file preview cleanup** — When switching nodes, previous file preview (iframe, PDF, table) must unmount cleanly; no memory leaks from `FilePreviewModal` components left mounted.
5. **Press/bounce on disabled/loading buttons** — Animation must not fire when `disabled` or `loading`; must not block click handler.

---

### Task 1: Create `useLicenseStatus` composable

**Files:**
- Create: `frontend/app/composables/useLicenseStatus.ts`
- Test: `frontend/app/composables/__tests__/useLicenseStatus.test.ts` (optional, manual verify via dev server)

**Interfaces:**
- Consumes: Tauri `license_status` + `activate_license` (via `window.__TAURI__.core.invoke`)
- Produces: `licenseStatus: Ref<LicenseStatus>`, `isLoading: Ref<boolean>`, `activate(key: string): Promise<LicenseStatus>`, `refresh(): Promise<void>`

- [ ] **Step 1.1: Write the composable skeleton with TypeScript types**

```typescript
// Types mirroring desktop/src-tauri/src/licensing.rs LicenseStatus
export interface LicenseStatus {
  state: 'none' | 'valid' | 'offline' | 'exhausted' | 'invalid'
  remaining: number | null
  expires_at: string | null
  label: string
  message: string
}

export function useLicenseStatus() {
  const licenseStatus = ref<LicenseStatus>({
    state: 'none',
    remaining: null,
    expires_at: null,
    label: '',
    message: 'Checking license…'
  })
  const isLoading = ref(false)
  // ...
}
```

- [ ] **Step 1.2: Implement `refresh()` — calls Tauri `license_status`, updates state**

```typescript
async function refresh() {
  if (!import.meta.client || !window.__TAURI__?.core?.invoke) return
  isLoading.value = true
  try {
    const status = await window.__TAURI__.core.invoke<LicenseStatus>('license_status')
    licenseStatus.value = status
  } catch (e) {
    licenseStatus.value = { state: 'invalid', remaining: null, expires_at: null, label: '', message: String(e) }
  } finally {
    isLoading.value = false
  }
}
```

- [ ] **Step 1.3: Implement `activate(key)` — calls Tauri `activate_license`, then refresh**

```typescript
async function activate(key: string) {
  if (!import.meta.client || !window.__TAURI__?.core?.invoke) throw new Error('Tauri not available')
  isLoading.value = true
  try {
    const status = await window.__TAURI__.core.invoke<LicenseStatus>('activate_license', { key })
    licenseStatus.value = status
    return status
  } finally {
    isLoading.value = false
  }
}
```

- [ ] **Step 1.4: Auto-refresh interval (30s) + `onMounted` initial refresh + cleanup**

```typescript
onMounted(() => { refresh(); const id = setInterval(refresh, 30000); onBeforeUnmount(() => clearInterval(id)) })
```

- [ ] **Step 1.5: Export composable and verify in browser dev console on desktop dev build**

Run: `pnpm dev` (desktop mode) → open console → `useLicenseStatus().refresh()` → inspect `licenseStatus.value`

---

### Task 2: Add license header badge + global banner + `/admin/keys` nav link in `layouts/default.vue`

**Files:**
- Modify: `frontend/app/layouts/default.vue`
- Test: Manual verify in browser (desktop + web portal modes)

**Interfaces:**
- Consumes: `useLicenseStatus()` composable (Task 1), `useRuntimeConfig()` for `desktopMode`/`standaloneMode`, `apiFetch` for `/auth/me` admin check
- Produces: Reactive badge in header, global banner (fixed top, dismissible when valid), conditional `/admin/keys` nav link

- [ ] **Step 2.1: Import composable and add license status to header nav (after theme toggle)**

```vue
<script setup>
const { licenseStatus, refresh } = useLicenseStatus()
const config = useRuntimeConfig()
const showAdminKeys = ref(false)
// admin check only in web portal mode
if (!config.public.standaloneMode && !config.public.desktopMode) {
  apiFetch('/auth/me').then(u => { if (u.role === 'admin') showAdminKeys.value = true }).catch(() => {})
}
</script>
```

- [ ] **Step 2.2: Add badge component in header nav (before theme toggle)**

```vue
<UButton v-if="licenseStatus.state !== 'none'" variant="ghost" color="neutral" size="sm" class="h-9 px-3 rounded-[10px] text-[12px] gap-1.5" :icon="licenseIcon(licenseStatus.state)" :class="licenseBadgeClass(licenseStatus.state)">
  {{ licenseLabel(licenseStatus.state) }}
  <span v-if="licenseStatus.remaining !== null" class="rounded-full bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono">{{ licenseStatus.remaining }} left</span>
</UButton>
```

- [ ] **Step 2.3: Add global fixed banner (top of page, below header) when `state === 'none' | 'exhausted' | 'invalid'`**

```vue
<div v-if="needsLicenseBanner" class="fixed top-15 left-0 right-0 z-40 bg-amber-50 dark:bg-amber-950/30 border-b border-amber-200 dark:border-amber-800 px-4 py-2.5 animate-slide-down">
  <div class="max-w-[1440px] mx-auto flex items-center justify-between gap-4 text-sm">
    <span>{{ licenseStatus.message || 'Access key required to run analyses.' }}</span>
    <UButton size="sm" color="amber" variant="solid" @click="openLicenseModal = true">Enter Access Key</UButton>
  </div>
</div>
```

- [ ] **Step 2.4: Add `/admin/keys` nav link (ghost button) when `showAdminKeys === true`**

```vue
<UButton v-if="showAdminKeys" to="/admin/keys" variant="ghost" color="neutral" size="sm" icon="i-lucide-key" class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro">Admin Keys</UButton>
```

- [ ] **Step 2.5: Add helper functions `licenseIcon`, `licenseBadgeClass`, `licenseLabel`, computed `needsLicenseBanner`**

```typescript
const licenseIcon = (s: LicenseStatus['state']) => s === 'valid' ? 'i-lucide-shield-check' : s === 'offline' ? 'i-lucide-wifi-off' : s === 'exhausted' ? 'i-lucide-alert-triangle' : 'i-lucide-shield-x'
const licenseBadgeClass = (s: LicenseStatus['state']) => s === 'valid' ? 'text-emerald-600 dark:text-emerald-400' : s === 'offline' ? 'text-amber-600 dark:text-amber-400' : s === 'exhausted' ? 'text-orange-600 dark:text-orange-400' : 'text-red-600 dark:text-red-400'
const licenseLabel = (s: LicenseStatus['state']) => s === 'valid' ? 'Licensed' : s === 'offline' ? 'Offline' : s === 'exhausted' ? 'Exhausted' : 'No Key'
const needsLicenseBanner = computed(() => ['none', 'exhausted', 'invalid'].includes(licenseStatus.value.state))
```

- [ ] **Step 2.6: Add `openLicenseModal` ref + `LicenseActivationModal` component import (Task 3)**

---

### Task 3: Create `LicenseActivationModal` component + integrate in `layouts/default.vue`

**Files:**
- Create: `frontend/app/components/LicenseActivationModal.vue`
- Modify: `frontend/app/layouts/default.vue` (import + use)
- Test: Manual verify — banner "Enter Access Key" → modal opens → enter valid key → badge updates

**Interfaces:**
- Consumes: `useLicenseStatus().activate(key)`, `licenseStatus` for current state
- Produces: Modal with key input, reason textarea, loading state, success/error toast, emits close

- [ ] **Step 3.1: Create modal component with key input + reason textarea + submit**

```vue
<script setup lang="ts">
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ (e: 'update:open', v: boolean): void }>()
const { activate, isLoading, licenseStatus } = useLicenseStatus()
const key = ref('')
const reason = ref('')
const error = ref('')

async function submit() {
  error.value = ''
  try {
    await activate(key.value.trim())
    emit('update:open', false)
    key.value = ''
    reason.value = ''
  } catch (e: any) {
    error.value = e.message
  }
}
</script>
<template>
  <UModal v-model:open="props.open" :ui="{ content: 'max-w-md' }">
    <template #title>Activate Access Key</template>
    <template #body>
      <div class="space-y-4">
        <UInput v-model="key" placeholder="ORK-XXXXX-XXXXX-XXXXX-XXXXX" class="w-full font-mono" />
        <UTextarea v-model="reason" placeholder="Reason for activation (optional)" rows="3" class="w-full" />
        <UAlert v-if="error" color="error" variant="subtle" :title="error" />
      </div>
    </template>
    <template #footer>
      <UButton variant="ghost" @click="$emit('update:open', false)">Cancel</UButton>
      <UButton color="primary" :loading="isLoading" @click="submit">Activate</UButton>
    </template>
  </UModal>
</template>
```

- [ ] **Step 3.2: Import and use in `layouts/default.vue`**

```vue
<LicenseActivationModal v-model:open="openLicenseModal" />
```

---

### Task 4: Add license start block in `pages/index.vue` `startWorkflow()`

**Files:**
- Modify: `frontend/app/pages/index.vue`
- Test: Manual verify — click "Start Analysis" without license → modal opens → enter key → workflow starts

**Interfaces:**
- Consumes: `useLicenseStatus()` (licenseStatus, activate, isLoading), existing `startWorkflow` logic
- Produces: Pre-flight license check in `startWorkflow`; if `state !== 'valid' && state !== 'offline'`, open modal; on success, proceed to `apiFetch('/projects/.../start')`

- [ ] **Step 4.1: Import `useLicenseStatus` and add `openLicenseModal` ref**

- [ ] **Step 4.2: Modify `startWorkflow` to check license before starting**

```typescript
async function startWorkflow() {
  if (!activeProjectId.value || !verifyResult.value?.ok) return
  // License gate
  if (licenseStatus.value.state !== 'valid' && licenseStatus.value.state !== 'offline') {
    openLicenseModal.value = true
    return
  }
  starting.value = true
  // ... existing start logic
}
```

- [ ] **Step 4.3: Add `LicenseActivationModal` to template (reuse from Task 3)**

```vue
<LicenseActivationModal v-model:open="openLicenseModal" @success="startWorkflow" />
```

- [ ] **Step 4.4: Handle modal success — re-run start logic after activation**

---

### Task 5: Convert `pages/index.vue` to stepper-based no-scroll upload flow

**Files:**
- Modify: `frontend/app/pages/index.vue`
- Test: Manual verify — three steps render horizontally, no vertical scroll, each step fills viewport height

**Interfaces:**
- Consumes: Existing state (`projectName`, `analysisMode`, `retentionPolicy`, `sheetFile`, `bedFile`, `verifyResult`, `verifying`, `starting`, `actionError`)
- Produces: `currentStep: Ref<1 | 2 | 3>` (1=Workflow & Files, 2=Verification, 3=Retention & Launch), horizontal step indicator, single active step view, next/back navigation

- [ ] **Step 5.1: Add `currentStep` ref + step navigation functions**

```typescript
const currentStep = ref<1 | 2 | 3>(1)
const nextStep = () => { if (currentStep.value < 3) currentStep.value++ }
const prevStep = () => { if (currentStep.value > 1) currentStep.value-- }
const goToStep = (n: 1 | 2 | 3) => { currentStep.value = n }
```

- [ ] **Step 5.2: Create horizontal step indicator component (inline in template)**

```vue
<div class="flex items-center gap-2 mb-6" role="tablist" aria-label="Analysis setup steps">
  <button v-for="s in [1,2,3]" :key="s" type="button" role="tab" :aria-selected="currentStep === s"
    :class="[currentStep === s ? 'text-slate-900 dark:text-white' : 'text-slate-400 dark:text-slate-500', 'flex items-center gap-2 px-3 py-2 rounded-[10px] transition']"
    @click="goToStep(s as 1|2|3)">
    <span :class="[currentStep === s ? 'bg-slate-900 dark:bg-white' : 'bg-slate-200 dark:bg-slate-700', 'flex h-6 w-6 items-center justify-center rounded-full text-xs font-bold']">{{ s }}</span>
    <span class="hidden sm:inline font-medium">{{ stepLabel(s) }}</span>
  </button>
  <div v-for="i in 2" :key="i" class="h-1 w-12 bg-slate-200 dark:bg-slate-700" />
</div>
```

- [ ] **Step 5.3: Wrap each step content in `v-show="currentStep === N"` with full-height container**

```vue
<div class="min-h-[calc(100vh-200px)]" v-show="currentStep === 1">
  <!-- Step 1: Workflow Cards + FilePond (existing UCard content) -->
</div>
<div class="min-h-[calc(100vh-200px)]" v-show="currentStep === 2">
  <!-- Step 2: Verification Diagnostics (existing UCard v-if="verifyResult") -->
</div>
<div class="min-h-[calc(100vh-200px)]" v-show="currentStep === 3">
  <!-- Step 3: Workflow Preview + Retention + Start (existing v-if="verifyResult?.ok") -->
</div>
```

- [ ] **Step 5.4: Add Next/Back buttons at bottom of each step (fixed or sticky)**

```vue
<div class="sticky bottom-0 bg-white/95 dark:bg-slate-950/95 backdrop-blur-sm border-t border-slate-200/80 dark:border-slate-800 px-4 py-3 flex justify-end gap-2">
  <UButton v-if="currentStep > 1" variant="ghost" @click="prevStep">Back</UButton>
  <UButton v-if="currentStep < 3" :loading="verifying || starting" @click="handleStepNext">{{ currentStep === 2 ? 'Verify & Continue' : 'Continue' }}</UButton>
  <UButton v-if="currentStep === 3" :loading="starting" @click="startWorkflow">Start Analysis</UButton>
</div>
```

- [ ] **Step 5.5: Implement `handleStepNext` — validates current step before advancing**

```typescript
function handleStepNext() {
  if (currentStep.value === 1) {
    if (!sheetFile.value) { actionError.value = 'Please provide a sample sheet'; return }
    verifyInputs().then(() => { if (verifyResult.value?.ok) nextStep() })
  } else if (currentStep.value === 2) {
    nextStep()
  }
}
```

- [ ] **Step 5.6: Keyboard navigation — Left/Right arrows change step, Enter on step button activates**

```typescript
onMounted(() => { window.addEventListener('keydown', onKeydown) })
onBeforeUnmount(() => { window.removeEventListener('keydown', onKeydown) })
function onKeydown(e: KeyboardEvent) {
  if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
  if (e.key === 'ArrowRight') nextStep()
  if (e.key === 'ArrowLeft') prevStep()
}
```

---

### Task 6: Add press/bounce button utility class in `assets/css/main.css`

**Files:**
- Modify: `frontend/app/assets/css/main.css`
- Test: Manual verify — all buttons show press (scale 0.98) + bounce (spring back) on click/tap

**Interfaces:**
- Produces: `.btn-press-bounce` utility class applicable to any `button`, `UButton`, `<a>` styled as button

- [ ] **Step 6.1: Add CSS keyframes + utility class**

```css
@keyframes btn-press {
  0% { transform: scale(1); }
  50% { transform: scale(0.97); }
  100% { transform: scale(1); }
}
.btn-press-bounce {
  transition: transform 60ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 60ms ease;
}
.btn-press-bounce:active:not(:disabled):not(.loading) {
  animation: btn-press 120ms cubic-bezier(0.22, 1, 0.36, 1);
}
.btn-press-bounce:focus-visible {
  outline: 2px solid #3b82f6;
  outline-offset: 2px;
}
```

- [ ] **Step 6.2: Apply `.btn-press-bounce` to all existing button classes**

```css
.btn-primary-pro { @extend .btn-press-bounce; /* existing styles */ }
.btn-secondary-pro { @extend .btn-press-bounce; /* existing styles */ }
```

**Note:** Tailwind v4 doesn't support `@extend`. Instead, add `.btn-press-bounce` to each button's `class` in Vue templates, or create a combined class in CSS using `@apply` (but `@apply` doesn't work for animations). Best approach: add `btn-press-bounce` to the `class` attribute of every button in Vue files. This will be done in Task 7.

---

### Task 7: Apply press/bounce class to all buttons across the app

**Files:**
- Modify: `frontend/app/layouts/default.vue`, `frontend/app/pages/index.vue`, `frontend/app/pages/projects/[id]/index.vue`, `frontend/app/pages/projects/index.vue`, `frontend/app/components/FilePreviewModal.vue`, `frontend/app/components/LicenseActivationModal.vue` (new)
- Test: Manual verify — every button shows press+bounce on click

**Interfaces:**
- Consumes: `.btn-press-bounce` from Task 6
- Produces: All interactive buttons have the animation

- [ ] **Step 7.1: Add `btn-press-bounce` to header nav buttons in `layouts/default.vue`**

```vue
<UButton ... class="... btn-press-bounce" ...>
```

- [ ] **Step 7.2: Add to all buttons in `pages/index.vue`** (workflow cards, FilePond not needed, Verify button, retention cards, Start button, stepper Next/Back)

- [ ] **Step 7.3: Add to all buttons in `pages/projects/[id]/index.vue`** (Stop/Resume/Fresh, log scope tabs, auto-scroll, file preview buttons)

- [ ] **Step 7.4: Add to all buttons in `pages/projects/index.vue`** (delete, etc.)

- [ ] **Step 7.5: Add to buttons in `FilePreviewModal.vue`** (Open Folder, Download, Search)

- [ ] **Step 7.6: Add to buttons in `LicenseActivationModal.vue`** (Cancel, Activate)

---

### Task 8: Resize FilePreviewModal to 60vw + blurred backdrop

**Files:**
- Modify: `frontend/app/components/FilePreviewModal.vue`
- Test: Manual verify — modal opens at 60vw, background blurred, content fits

**Interfaces:**
- Consumes: Existing props (`open`, `projectId`, `projectDir`, `path`)
- Produces: `w-[60vw] max-w-[60vw]` content width, `backdrop-blur-md` on USlideover overlay

- [ ] **Step 8.1: Change content width class**

```vue
<USlideover ... :ui="{ content: 'w-[60vw] max-w-[60vw] sm:max-w-[60vw]' }" ...>
```

- [ ] **Step 8.2: Add backdrop blur via custom overlay slot or CSS**

```vue
<!-- USlideover doesn't expose backdrop slot directly; add global CSS -->
```

```css
/* In main.css */
.ui-slideover-overlay {
  backdrop-filter: blur(8px);
  background-color: rgba(15, 23, 42, 0.35);
}
```

- [ ] **Step 8.3: Verify on desktop + web — modal centered, 60vw, backdrop blurred, no horizontal scroll**

---

### Task 9: Create unified node-click side panel on results page (`projects/[id]/index.vue`)

**Files:**
- Modify: `frontend/app/pages/projects/[id]/index.vue`
- Remove: `FilePreviewModal` usage (replaced by inline preview in side panel)
- Test: Manual verify — click workflow node → right panel opens (60vw, blurred) → shows files → click file → preview renders in same panel → click another file → preview updates → click outside/close → panel closes

**Interfaces:**
- Consumes: `wfState.nodes`, `selectedStageId`, `projectId`, `projectDir`, existing `openPreview` logic
- Produces: `sidePanelOpen: Ref<boolean>`, `sidePanelFiles: Ref<string[]>`, `sidePanelPreviewPath: Ref<string | null>`, `sidePanelFileKind: Ref<FileKind>`, right-side panel component (inline or extracted) with file list + inline preview area

- [ ] **Step 9.1: Add side panel state refs**

```typescript
const sidePanelOpen = ref(false)
const sidePanelFiles = ref<string[]>([])
const sidePanelPreviewPath = ref<string | null>(null)
const sidePanelFileKind = ref<FileKind>('download')
```

- [ ] **Step 9.2: Modify `@select` on WorkflowLinkerGraph to open side panel + load files**

```typescript
function onNodeSelect(id: string) {
  selectedStageId.value = id
  const node = wfState.value?.nodes.find(n => n.id === id)
  if (node) {
    sidePanelFiles.value = node.outputs || []
    sidePanelOpen.value = true
    sidePanelPreviewPath.value = null
  }
}
```

```vue
<WorkflowLinkerGraph ... @select="onNodeSelect" />
```

- [ ] **Step 9.3: Create side panel markup (right side, 60vw, blurred backdrop, fixed)**

```vue
<Teleport to="body">
  <div v-if="sidePanelOpen" class="fixed inset-0 z-50 flex justify-end" @click.self="sidePanelOpen = false">
    <div class="absolute inset-0 bg-slate-950/30 backdrop-blur-md" />
    <div class="relative w-[60vw] max-w-[60vw] h-full bg-white dark:bg-slate-950 shadow-2xl flex flex-col">
      <!-- Header -->
      <div class="flex items-center justify-between p-4 border-b border-slate-200 dark:border-slate-800">
        <h3 class="font-semibold">{{ selectedNode?.label }} Outputs</h3>
        <UButton size="sm" variant="ghost" icon="i-lucide-x" @click="sidePanelOpen = false" />
      </div>
      <!-- File List -->
      <div class="flex-1 overflow-y-auto p-4 space-y-2">
        <button v-for="f in sidePanelFiles" :key="f" @click="previewInPanel(f)"
          class="w-full text-left px-3 py-2 rounded-[10px] border border-slate-200 dark:border-slate-700 hover:bg-indigo-50/50 dark:hover:bg-indigo-950/30 transition btn-press-bounce">
          <span class="font-mono text-xs truncate block">{{ f }}</span>
        </button>
        <div v-if="!sidePanelFiles.length" class="text-center text-slate-500 py-8 text-sm">No files yet</div>
      </div>
      <!-- Inline Preview Area -->
      <div v-if="sidePanelPreviewPath" class="border-t border-slate-200 dark:border-slate-800 p-4 h-[50vh] overflow-auto">
        <!-- Render preview based on sidePanelFileKind (reuse FilePreviewModal logic inline) -->
        <FastqViewer v-if="sidePanelFileKind === 'fastq'" :project-id="projectId" :path="sidePanelPreviewPath" />
        <BamViewer v-else-if="sidePanelFileKind === 'bam'" :project-id="projectId" :path="sidePanelPreviewPath" />
        <TablePreview v-else-if="sidePanelFileKind === 'table'" :project-id="projectId" :path="sidePanelPreviewPath" />
        <iframe v-else-if="sidePanelFileKind === 'html' || sidePanelFileKind === 'pdf'" :src="previewUrl" class="w-full h-full rounded-lg border" />
        <div v-else class="flex items-center justify-center h-full text-slate-500">Use Open Folder / Download</div>
      </div>
    </div>
  </div>
</Teleport>
```

- [ ] **Step 9.4: Implement `previewInPanel(path)` — sets preview path + kind, loads table if needed**

```typescript
function previewInPanel(path: string) {
  sidePanelPreviewPath.value = path
  sidePanelFileKind.value = getFileKind(path)
  if (sidePanelFileKind.value === 'table') loadTablePreview(path)
}
```

- [ ] **Step 9.5: Extract table preview logic from FilePreviewModal into reusable composable or inline function**

```typescript
const tablePreviewCols = ref<string[]>([])
const tablePreviewRows = ref<Record<string, string>[]>([])
const tablePreviewLoading = ref(false)

async function loadTablePreview(path: string) {
  tablePreviewLoading.value = true
  try {
    const data = await apiFetch<{ columns: string[]; rows: Record<string, string>[] }>(
      `/projects/${projectId.value}/preview/table`,
      { query: { path, limit: 200 } }
    )
    tablePreviewCols.value = data.columns
    tablePreviewRows.value = data.rows
  } finally {
    tablePreviewLoading.value = false
  }
}
```

- [ ] **Step 9.6: Remove `FilePreviewModal` component usage from template (line 472-477)**

- [ ] **Step 9.7: Add ESC key to close side panel**

```typescript
onMounted(() => { window.addEventListener('keydown', onEsc) })
onBeforeUnmount(() => { window.removeEventListener('keydown', onEsc) })
function onEsc(e: KeyboardEvent) { if (e.key === 'Escape') sidePanelOpen.value = false }
```

---

### Task 10: Self-review + integration verification

**Files:**
- All modified files
- Test: Full manual walkthrough in desktop dev build + web portal mode

**Checklist:**
- [ ] License badge shows correct state (none/valid/offline/exhausted/invalid) with correct colors
- [ ] Global banner appears when license missing/exhausted/invalid; dismissible via modal
- [ ] `/admin/keys` link visible only in web portal mode + admin role
- [ ] License activation modal works (key + reason → activate → badge updates)
- [ ] `startWorkflow` blocks on invalid license, opens modal, proceeds after activation
- [ ] Stepper on index page: 3 steps, horizontal indicator, no vertical scroll, keyboard nav works
- [ ] Press/bounce animation on ALL buttons (header, workflow cards, verify, retention, start, stepper nav, results page actions, side panel)
- [ ] FilePreviewModal / side panel: 60vw width, blurred backdrop, centered
- [ ] Results page: click workflow node → side panel opens with files → click file → inline preview → click another → preview updates → ESC/click-outside closes
- [ ] No console errors, no memory leaks (preview iframes unmount on panel close)
- [ ] Desktop build verified locally (Tauri `pnpm tauri dev` or built AppImage)
- [ ] Web portal mode verified (NUXT_PUBLIC_STANDALONE_MODE=false)

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-12-13-license-ui-ux-overhaul.md`. Please review the plan. Does it capture what you want?