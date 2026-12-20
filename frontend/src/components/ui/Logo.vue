<script setup lang="ts">
// Буква «М» из столбиков эквалайзера; inverse — белая плашка для оранжевого фона
withDefaults(defineProps<{ size?: number; inverse?: boolean }>(), { size: 32 })
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" class="shrink-0" aria-hidden="true">
    <rect width="32" height="32" rx="8" :fill="inverse ? '#ffffff' : 'var(--color-brand)'" />
    <g :fill="inverse ? 'var(--color-brand)' : '#ffffff'">
      <rect x="6.5" y="8" width="3" height="16" rx="1.5" />
      <rect x="11" y="13" width="3" height="11" rx="1.5" />
      <rect x="15.5" y="17" width="3" height="7" rx="1.5" />
      <rect x="20" y="13" width="3" height="11" rx="1.5" />
      <rect x="24.5" y="8" width="3" height="16" rx="1.5" />
    </g>
  </svg>
</template>
