<script setup lang="ts">
import { useLicenseStatus } from '@/composables/useLicenseStatus'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'activated'): void
}>()

const { activate, isLoading, licenseStatus } = useLicenseStatus()
const key = ref('')
const error = ref('')

const submit = async () => {
  error.value = ''
  try {
    const status = await activate(key.value.trim())
    emit('update:open', false)
    emit('activated')
    key.value = ''
  } catch (e: any) {
    error.value = e?.message || String(e)
  }
}
</script>

<template>
  <UModal
    :open="props.open"
    title="Activate Access Key"
    :ui="{ content: 'max-w-md w-full' }"
    @update:open="val => emit('update:open', val)"
    @keydown.escape="emit('update:open', false)"
  >
    <template #body>
      <div class="space-y-4">
        <UInput
          v-model="key"
          placeholder="ORK-XXXXX-XXXXX-XXXXX-XXXXX"
          class="w-full font-mono"
          :disabled="isLoading"
          @keydown.enter="submit"
        />
        <UAlert v-if="error" color="error" variant="subtle" :title="error" />
        <div v-if="licenseStatus.state !== 'none'" class="rounded-[12px] border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 px-3 py-2.5 text-xs text-slate-600 dark:text-slate-300 space-y-1">
          <div class="font-medium text-slate-800 dark:text-slate-100">
            {{ licenseStatus.label || 'Access Key' }}
            <span class="ml-1.5 font-mono text-[11px] text-slate-500">({{ licenseStatus.state }})</span>
          </div>
          <div v-if="licenseStatus.remaining !== null">Remaining analyses: <span class="font-mono font-semibold">{{ licenseStatus.remaining }}</span></div>
          <div v-if="licenseStatus.expires_at">Expires: <span class="font-mono">{{ new Date(licenseStatus.expires_at).toLocaleDateString() }}</span></div>
          <div v-if="licenseStatus.message">{{ licenseStatus.message }}</div>
        </div>
      </div>
    </template>
    <template #footer>
      <UButton variant="ghost" class="btn-press-bounce" @click="emit('update:open', false)" :disabled="isLoading">Cancel</UButton>
      <UButton color="primary" class="btn-press-bounce" :loading="isLoading" @click="submit">Activate</UButton>
    </template>
  </UModal>
</template>
