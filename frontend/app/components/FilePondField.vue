<script setup lang="ts">
import * as FilePond from 'filepond'
import 'filepond/dist/filepond.min.css'

const props = defineProps<{
  labelIdle: string
  accept?: string
}>()

const emit = defineEmits<{
  (e: 'change', file: File | null): void
}>()

const inputEl = ref<HTMLInputElement | null>(null)
let pond: FilePond.FilePond | null = null

onMounted(() => {
  if (!import.meta.client || !inputEl.value) return
  pond = FilePond.create(inputEl.value, {
    allowMultiple: false,
    instantUpload: false,
    credits: false,
    labelIdle: props.labelIdle,
    onaddfile: (_err, item) => {
      emit('change', (item?.file as File) || null)
    },
    onremovefile: () => {
      emit('change', null)
    },
  })
})

onBeforeUnmount(() => {
  pond?.destroy()
  pond = null
})
</script>

<template>
  <div class="oraraksha-pond">
    <input ref="inputEl" type="file" :accept="accept" />
  </div>
</template>

<style>
.oraraksha-pond .filepond--panel-root {
  background-color: rgb(248 250 252);
  border: 1.5px dashed rgb(203 213 225);
  border-radius: 0.75rem;
}
.dark .oraraksha-pond .filepond--panel-root {
  background-color: rgb(15 23 42);
  border-color: rgb(51 65 85);
}
.oraraksha-pond .filepond--drop-label {
  color: rgb(71 85 105);
  font-family: var(--font-sans);
  font-size: 0.875rem;
}
.dark .oraraksha-pond .filepond--drop-label {
  color: rgb(203 213 225);
}
.oraraksha-pond .filepond--label-action {
  color: rgb(13 148 136);
  text-decoration-color: rgb(13 148 136);
  font-weight: 600;
}
</style>
