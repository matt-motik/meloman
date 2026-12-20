<script setup lang="ts">
defineProps<{ hover?: boolean }>()
</script>

<template>
  <div
    :class="[
      'rounded-lg border border-line bg-card shadow-[0_1px_2px_rgba(23,21,15,0.05)]',
      hover && 'card-hover',
    ]"
  >
    <slot />
  </div>
</template>
