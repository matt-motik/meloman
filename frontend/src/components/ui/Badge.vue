<script setup lang="ts">
export type Tone = 'brand' | 'ok' | 'err' | 'info' | 'mut'

withDefaults(defineProps<{ tone?: Tone; dot?: boolean }>(), { tone: 'mut' })

const tones: Record<Tone, string> = {
  brand: 'border-brand/30 bg-brand/10 text-brand-ink',
  ok: 'border-ok/30 bg-ok/10 text-ok-ink',
  err: 'border-err/30 bg-err/10 text-err-ink',
  info: 'border-info/30 bg-info/10 text-info-ink',
  mut: 'border-line2 bg-soft text-mut-ink',
}
const dots: Record<Tone, string> = {
  brand: 'bg-brand dot-amber',
  ok: 'bg-ok',
  err: 'bg-err',
  info: 'bg-info',
  mut: 'bg-faint',
}
</script>

<template>
  <span
    :class="[
      'inline-flex h-6 items-center gap-1.5 rounded border px-2.5 text-[10.5px] font-extrabold tracking-[0.08em] whitespace-nowrap uppercase',
      tones[tone],
    ]"
  >
    <i v-if="dot" :class="['h-1.5 w-1.5 rounded-full', dots[tone]]" />
    <slot />
  </span>
</template>
