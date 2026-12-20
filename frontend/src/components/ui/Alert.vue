<script setup lang="ts">
import { CircleAlert, Info } from 'lucide-vue-next'

withDefaults(defineProps<{ tone?: 'err' | 'info' }>(), { tone: 'err' })
</script>

<template>
  <div
    role="alert"
    :class="[
      'flex items-start gap-2.5 rounded-md border px-3 py-2.5 text-[13.5px] font-semibold',
      tone === 'err'
        ? 'border-err/30 bg-err/[0.08] text-err-ink'
        : 'border-info/30 bg-info/[0.08] text-info-ink',
    ]"
  >
    <component :is="tone === 'err' ? CircleAlert : Info" :size="16" class="mt-0.5 shrink-0" />
    <div class="min-w-0"><slot /></div>
  </div>
</template>
