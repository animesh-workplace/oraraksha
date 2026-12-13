<script setup lang="ts">
import { useLicenseStatus, type LicenseStatus } from '@/composables/useLicenseStatus'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'activated'): void
}>()

const { activate, isLoading, licenseStatus } = useLicenseStatus()
const key = ref('')
const reason = ref('')
const error = ref('')

const submit = async () => {
  error.value = ''
  try {
    const status = await activate(key.value.trim())
    emit('update:open', false)
    emit('activated')
    key.value = ''
    reason.value = ''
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
        <UTextarea
          v-model="reason"
          placeholder="Reason for activation (optional)"
          rows="3"
          class="w-full"
          :disabled="isLoading"
        />
        <UAlert v-if="error" color="error" variant="subtle" :title="error" />
        <div v-if="licenseStatus.message && licenseStatus.state !== 'none'" class="text-xs text-slate-500 dark:text-slate-400">
          Status: {{ licenseStatus.message }}
        </div>
      </div>
    </template>
    <template #footer>
      <UButton variant="ghost" class="btn-press-bounce" @click="emit('update:open', false)" :disabled="isLoading">Cancel</UButton>
      <UButton color="primary" class="btn-press-bounce" :loading="isLoading" @click="submit">Activate</UButton>
    </template>
  </UModal>
</template>