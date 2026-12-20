<script setup lang="ts">
defineProps<{ label: string; error?: string | string[]; hint?: string }>()
</script>

<template>
  <label :class="['block', error?.length && 'field-invalid']">
    <span class="mb-1.5 block text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
      {{ label }}
    </span>
    <slot />
    <span v-if="error?.length" class="mt-1 block text-[12px] font-bold text-err-ink" role="alert">
      {{ Array.isArray(error) ? error.join(' ') : error }}
    </span>
    <span v-else-if="hint" class="mt-1 block text-[11.5px] text-mut-ink">{{ hint }}</span>
  </label>
</template>
