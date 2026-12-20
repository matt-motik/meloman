<script setup lang="ts">
withDefaults(
  defineProps<{ value: number; tone?: 'brand' | 'ok' | 'err' | 'info'; active?: boolean }>(),
  { tone: 'brand' },
)

const colors = { brand: 'bg-brand', ok: 'bg-ok', err: 'bg-err', info: 'bg-info' }
</script>

<template>
  <div
    class="h-1.5 w-full overflow-hidden rounded-full bg-line"
    role="progressbar"
    :aria-valuenow="Math.round(value)"
    aria-valuemin="0"
    aria-valuemax="100"
  >
    <div
      :class="[
        'h-full rounded-full transition-[width] duration-500 ease-out',
        colors[tone],
        active && 'bar-active',
      ]"
      :style="{ width: `${Math.min(100, Math.max(0, value))}%` }"
    />
  </div>
</template>
