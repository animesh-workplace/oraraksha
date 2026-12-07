<script setup lang="ts">
const route = useRoute()
const router = useRouter()

onMounted(() => {
  void router.replace(`/projects/${route.params.id}?tab=stage`)
})
</script>

<template>
  <div class="panel" style="text-align: center; padding: 2rem;">
    Opening unified staging studio...
  </div>
</template>
