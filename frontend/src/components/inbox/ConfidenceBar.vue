<script setup lang="ts">
import { computed } from 'vue'

import Progress from '@/components/ui/Progress.vue'

const props = defineProps<{ value?: number | null }>()

// От 85 — зелёный, от 55 — оранжевый, ниже — красный
const tone = computed(() =>
  (props.value ?? 0) >= 85 ? 'ok' : (props.value ?? 0) >= 55 ? 'brand' : 'err',
)
const text = { ok: 'text-ok-ink', brand: 'text-brand-ink', err: 'text-err-ink' }
</script>

<template>
  <span
    class="flex items-center gap-2"
    :title="value == null ? 'Достоверность не определена' : undefined"
  >
    <span class="w-[60px] shrink-0"><Progress :value="value ?? 0" :tone="tone" /></span>
    <span :class="['font-mono text-[12.5px]', value == null ? 'text-mut' : text[tone]]">
      {{ value == null ? '—' : `${value} %` }}
    </span>
  </span>
</template>
