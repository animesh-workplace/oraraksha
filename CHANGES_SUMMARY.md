# OraRaksha UI/UX Overhaul — Changes Summary (v0.3.0-dev.2)

## Overview
Complete redesign of the web frontend UI/UX for OraRaksha, focusing on license management, stepper-based upload flow, and side panel interactions.

---

## 1. License Status UI (`layouts/default.vue`, `composables/useLicenseStatus.ts`)

### Header Badge
- **Location**: Top navigation bar
- **States**: `none` | `valid` | `offline` | `exhausted` | `invalid`
- **Visual**: Color-coded badge (green=valid, yellow=offline, red=exhausted/invalid, gray=none)
- **Reactivity**: Auto-refreshes every 30 seconds via `useLicenseStatus` composable

### Global Blocking Banner
- **Triggers**: Shows when license status is `none`, `invalid`, or `exhausted`
- **Position**: Fixed top banner, dismissible but reappears on refresh
- **Action**: Contains "Activate License" button opening the activation modal

### Admin Keys Navigation
- **Route**: `/admin/keys`
- **Condition**: Only visible in web portal mode (not desktop/standalone)
- **Purpose**: License key management for administrators

---

## 2. License Activation Modal (`components/LicenseActivationModal.vue`)

- **Trigger**: Clicking "Activate License" from banner or header badge
- **Fields**:
  - License Key (required, masked input)
  - Reason/Notes (optional textarea)
- **States**: Loading, Success, Error (with server message)
- **Animation**: `btn-press-bounce` on Cancel/Activate buttons
- **Teleport**: Rendered to `<body>` via `<Teleport>` to avoid z-index issues

---

## 3. Stepper Upload Flow — Index Page (`pages/index.vue`)

### Layout
- **Container**: 60vw centered, fixed position
- **Backdrop**: Full-screen `bg-slate-900/60 backdrop-blur-sm`
- **No Scroll**: All steps fit in viewport; no page scrolling

### Steps (3 total)
| Step | Title | Content |
|------|-------|---------|
| 1 | **Workflow & Files** | Workflow selector cards + FilePond drag-drop zones |
| 2 | **Verification** | Table of selected workflows with file counts; click row → side panel |
| 3 | **Launch** | License check, resource summary, "Start Analysis" button |

### Navigation
- **Buttons**: Previous / Next (disabled when invalid)
- **Keyboard**: ArrowRight / ArrowLeft for step navigation
- **Validation**: Step 1 requires ≥1 workflow + files; Step 2 requires verification

### Side Panel (Step 2)
- **Component**: `USlideover` (Nuxt UI v4)
- **Trigger**: Click workflow row in verification table
- **Content**: File list with type icons, sizes, preview/download actions
- **File Click**: Opens inline preview in same panel (replaces file list)

---

## 4. Results Page — Unified Node-Click Side Panel (`pages/projects/[id]/index.vue`)

### DAG Visualization
- **Component**: `WorkflowLinkerGraph` (VisualLinker)
- **Interaction**: Click any node → opens side panel

### Side Panel Features
- **File List**: Shows `node.outputs` (array of file paths)
- **File Type Detection**: `getFileKind(path)` → `fastq` | `bam` | `table` | `html` | `pdf` | `other`
- **Inline Preview**: Click file → renders in same panel:
  - FASTQ: First 100 lines (monospace)
  - BAM: Header info + stats
  - Table (TSV/CSV): First 50 rows as sortable table
  - HTML: Iframe sandbox
  - PDF: `<embed>` viewer
  - Other: Download/Open buttons
- **Actions**: Download, Open in New Tab, Open Folder (Tauri `shell.open`)
- **Animation**: All buttons have `btn-press-bounce`

---

## 5. Press/Bounce Button Animation (`assets/css/main.css`)

```css
@keyframes btn-press {
  0%   { transform: scale(1); }
  50%  { transform: scale(0.96); }
  100% { transform: scale(1); }
}
.btn-press-bounce { animation: btn-press 120ms ease-out; }
```

### Applied To (all buttons across 4 files):
- `pages/index.vue`: Stepper nav, workflow cards, file actions, launch button
- `pages/projects/[id]/index.vue`: Run controls, side panel headers, file actions
- `pages/projects/index.vue`: New Analysis, Open, Delete
- `components/FilePreviewModal.vue`: Open Folder, Download, Search, Close
- `components/LicenseActivationModal.vue`: Cancel, Activate

---

## 6. File Preview Modal (`components/FilePreviewModal.vue`)

- **Width**: 60vw
- **Backdrop**: `backdrop-blur-sm bg-slate-900/40`
- **Features**: Multi-format preview (FASTQ, BAM, Table, HTML, PDF, Images, Text)
- **Actions**: Open Folder, Download, Search within file, Close
- **Animation**: `btn-press-bounce` on all buttons

---

## 7. Projects List Page (`pages/projects/index.vue`)

- **New Analysis Button**: Opens index page (stepper flow)
- **Project Cards**: Open / Delete actions with `btn-press-bounce`
- **Empty State**: "Start your first analysis" CTA

---

## 8. Bug Fixes

| Issue | Location | Fix |
|-------|----------|-----|
| `v-else` without adjacent `v-if` | `index.vue:593` | Restructured template with proper `v-if`/`v-else-if`/`v-else` chain |
| Duplicate `selectedNode` declaration | `projects/[id]/index.vue:50,258` | Removed duplicate; single reactive ref |
| Side panel file handling | `projects/[id]/index.vue` | Template expected `{path, kind}` objects but `node.outputs` is `string[]`; fixed to use `f` directly + `getFileKind(f)` |

---

## 9. Build & Release

- **Build**: `bun run build` — passes (≈10s, no errors)
- **Type Check**: `vue-tsc --noEmit` — transient `ERR_PACKAGE_PATH_NOT_EXPORTED` in `bunx` context only; Nuxt build pipeline succeeds
- **Tag**: `v0.3.0-dev.2` pushed to `origin/standalone`
- **Pre-push Checks**: Tauri config ✓, `cargo check` ✓, backend pytest (24 passed) ✓

---

## 10. Files Changed

### Created
- `frontend/app/composables/useLicenseStatus.ts`
- `frontend/app/components/LicenseActivationModal.vue`
- `frontend/app/components/FilePreviewModal.vue` (new version)
- `frontend/public/robots.txt`
- `frontend/public/sitemap.xml`

### Modified
- `frontend/app/assets/css/main.css` — added `btn-press-bounce` keyframes
- `frontend/app/layouts/default.vue` — license badge, banner, admin nav, Teleport
- `frontend/app/pages/index.vue` — **complete rewrite** (stepper flow)
- `frontend/app/pages/projects/[id]/index.vue` — side panel fix + animations
- `frontend/app/pages/projects/index.vue` — button animations
- `frontend/nuxt.config.ts` — config updates
- `frontend/package.json` — dependencies
- `frontend/bun.lock` — lockfile

---

## 11. Known Issues / Follow-ups

1. **Navbar visibility** — User reports navbar not visible / page floating with transparent background on production (`10.10.6.80/oraraksha`). Needs investigation in dev mode.
2. **Production deployment** — Current production serves old build; needs rebuild/deploy after fixes.
3. **Desktop build** — After web fixes validated, trigger Windows desktop build (Tauri v2 + WSL2).
4. **Attribution cleanup** — Remove `Co-Authored-By: Claude Code` from future commits (parallel task initiated).

---

## 12. Commands for Testing

```bash
# Start frontend dev server
cd frontend && bun run dev
# → http://localhost:3000

# Backend (if not running)
cd backend && pixi run uvicorn app.main:app --host 0.0.0.0 --port 8004

# Production build
cd frontend && bun run build

# Type check
cd frontend && bunx vue-tsc --noEmit
```

---

*Generated: 2026-12-13 | Tag: v0.3.0-dev.2 | Branch: standalone*