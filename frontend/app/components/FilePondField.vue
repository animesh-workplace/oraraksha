<script setup lang="ts">
import * as FilePond from "filepond";
import "filepond/dist/filepond.min.css";

const props = defineProps<{
  labelIdle?: string;
  title?: string;
  subtitle?: string;
  accept?: string;
  tone?: "indigo" | "sky" | "mint";
}>();

const emit = defineEmits<{
  (e: "change", file: File | null): void;
}>();

const inputEl = ref<HTMLInputElement | null>(null);
let pond: FilePond.FilePond | null = null;

function buildIdleTemplate() {
  const headline =
    props.title ||
    'Drop file here or <span class="filepond--label-action">Browse</span>';
  const sub = props.subtitle || "Drag and drop or select from your computer";
  if (props.labelIdle && !props.title) {
    return `
      <div class="oraraksha-pond-idle">
        <div class="oraraksha-pond-icon" aria-hidden="true">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
            <polyline points="17 8 12 3 7 8"/>
            <line x1="12" y1="3" x2="12" y2="15"/>
          </svg>
        </div>
        <div class="oraraksha-pond-copy">
          <div class="oraraksha-pond-title">${props.labelIdle}</div>
          <div class="oraraksha-pond-sub">${sub}</div>
        </div>
      </div>
    `;
  }
  return `
    <div class="oraraksha-pond-idle">
      <div class="oraraksha-pond-icon" aria-hidden="true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
          <polyline points="17 8 12 3 7 8"/>
          <line x1="12" y1="3" x2="12" y2="15"/>
        </svg>
      </div>
      <div class="oraraksha-pond-copy">
        <div class="oraraksha-pond-title">${headline}</div>
        <div class="oraraksha-pond-sub">${sub}</div>
      </div>
    </div>
  `;
}

onMounted(() => {
  if (!import.meta.client || !inputEl.value) return;
  pond = FilePond.create(inputEl.value, {
    allowMultiple: false,
    instantUpload: false,
    credits: false,
    stylePanelLayout: undefined,
    labelIdle: buildIdleTemplate(),
    onaddfile: (_err, item) => {
      emit("change", (item?.file as File) || null);
    },
    onremovefile: () => {
      emit("change", null);
    },
  });
});

onBeforeUnmount(() => {
  pond?.destroy();
  pond = null;
});
</script>

<template>
  <div class="oraraksha-pond" :class="tone ? `oraraksha-pond--${tone}` : ''">
    <input ref="inputEl" type="file" :accept="accept" />
  </div>
</template>

<style>
.oraraksha-pond .filepond--root {
  margin-bottom: 0;
  font-family: var(--font-sans);
}

.oraraksha-pond {
  --pond-start: #c9d6ff;
  --pond-end: #dce5ff;
}

.oraraksha-pond--sky {
  --pond-start: #a7dcf8;
  --pond-end: #ccebfb;
}

.oraraksha-pond--mint {
  --pond-start: #c8eed8;
  --pond-end: #e1f7eb;
}

.dark .oraraksha-pond {
  --pond-start: #1e294a;
  --pond-end: #1a2442;
}

.dark .oraraksha-pond--sky {
  --pond-start: #12324a;
  --pond-end: #0f2a3e;
}

.dark .oraraksha-pond--mint {
  --pond-start: #11352a;
  --pond-end: #0e2c23;
}

.oraraksha-pond .filepond--panel-root {
  background: linear-gradient(155deg, var(--pond-start), var(--pond-end)) !important;
  border: 1.5px dashed rgba(100, 116, 139, 0.35);
  border-radius: 14px;
  transition: background 220ms ease, border-color 160ms ease;
}

.oraraksha-pond .filepond--root:hover .filepond--panel-root {
  border-color: rgba(15, 23, 42, 0.55);
}

.dark .oraraksha-pond .filepond--panel-root {
  border-color: rgba(148, 163, 184, 0.28);
}

.dark .oraraksha-pond .filepond--root:hover .filepond--panel-root {
  border-color: #94a3b8;
}

.oraraksha-pond .filepond--drop-label {
  min-height: 88px;
  padding: 0 14px;
  color: #334155;
}

.dark .oraraksha-pond .filepond--drop-label {
  color: #cbd5e1;
}

.oraraksha-pond-idle {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 11px;
  text-align: left;
  padding: 4px 2px;
}

.oraraksha-pond-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.92);
  color: #0f172a;
  border: 1px solid rgba(255, 255, 255, 0.95);
  box-shadow: 0 2px 6px -2px rgba(15, 23, 42, 0.1);
}

.oraraksha-pond-icon svg {
  width: 15px;
  height: 15px;
}

.dark .oraraksha-pond-icon {
  background: rgba(30, 41, 59, 0.9);
  color: #f8fafc;
  border-color: #334155;
}

.oraraksha-pond-copy {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.oraraksha-pond .filepond--root .oraraksha-pond-title {
  font-size: 0.85rem;
  font-weight: 500;
  color: #0f172a;
  line-height: 1.3;
}

.dark .oraraksha-pond .filepond--root .oraraksha-pond-title {
  color: #f1f5f9;
}

.oraraksha-pond .filepond--root .oraraksha-pond-sub {
  font-size: 0.8rem;
  color: #475569;
  line-height: 1.35;
}

.dark .oraraksha-pond .filepond--root .oraraksha-pond-sub {
  color: #94a3b8;
}

.oraraksha-pond .filepond--label-action {
  color: #0f172a;
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: #94a3b8;
  text-underline-offset: 3px;
}

.oraraksha-pond .filepond--label-action:hover {
  text-decoration-color: #0f172a;
}

.dark .oraraksha-pond .filepond--label-action {
  color: #f8fafc;
  text-decoration-color: #64748b;
}

/* Sleek attached file pill */
.oraraksha-pond .filepond--item-panel {
  background-color: #0f172a;
  border-radius: 11px;
}

.dark .oraraksha-pond .filepond--item-panel {
  background-color: #1e293b;
}

.oraraksha-pond .filepond--file-info-main {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  font-weight: 500;
}

.oraraksha-pond .filepond--file-action-button {
  cursor: pointer;
}
</style>
