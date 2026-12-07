<script setup lang="ts">
import { Icon } from '@iconify/vue'

withDefaults(
  defineProps<{
    name: string
    size?: string | number
  }>(),
  { size: 18 },
)
</script>

<template>
  <Icon :icon="`solar:${name}`" :width="size" :height="size" class="solar-icon" aria-hidden="true" />
</template>
