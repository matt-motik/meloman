<script setup lang="ts">
import { Pause, Play } from 'lucide-vue-next'

withDefaults(defineProps<{ playing?: boolean; size?: number; disabled?: boolean }>(), {
  size: 44,
})
defineEmits<{ click: [event: MouseEvent] }>()
</script>

<template>
  <button
    type="button"
    :disabled="disabled"
    :style="{ width: `${size}px`, height: `${size}px` }"
    :aria-label="playing ? 'Пауза' : 'Играть'"
    class="flex shrink-0 items-center justify-center rounded-full bg-brand text-white shadow-[0_10px_26px_-8px_rgba(255,85,0,0.65)] transition-all duration-200 hover:scale-105 hover:bg-deep active:scale-95 disabled:pointer-events-none disabled:opacity-40"
    @click.stop="$emit('click', $event)"
  >
    <Pause v-if="playing" :size="size * 0.42" class="fill-current" />
    <Play v-else :size="size * 0.42" class="ml-[2px] fill-current" />
  </button>
</template>
