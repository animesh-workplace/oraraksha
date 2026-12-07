<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    text: string
    tag?: 'h1' | 'h2' | 'h3' | 'p'
    italicPart?: string
  }>(),
  { tag: 'h2', italicPart: '' },
)

const tokens = computed(() => {
  const words = props.text.trim().split(/\s+/)
  return words.map((w) => ({
    word: w,
    italic: props.italicPart ? props.italicPart.split(/\s+/).includes(w.replace(/[.,;:—]/g, '')) : false,
  }))
})
</script>

<template>
  <component :is="tag" class="split-heading" :aria-label="text">
    <span class="sr-only">{{ text }}</span>
    <span aria-hidden="true" class="split-visual">
      <span v-for="(tok, idx) in tokens" :key="idx" class="word-clip">
        <span class="word-inner" :class="{ 'word-italic': tok.italic }">{{ tok.word }}</span>
        <span v-if="idx < tokens.length - 1">&nbsp;</span>
      </span>
    </span>
  </component>
</template>
