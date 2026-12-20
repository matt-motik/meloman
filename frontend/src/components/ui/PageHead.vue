<script setup lang="ts">
defineProps<{ kicker?: string; title: string; sub?: string }>()
</script>

<template>
  <div class="mb-6 flex flex-wrap items-end justify-between gap-5">
    <div class="min-w-0 flex-[1_1_320px]">
      <p
        v-if="kicker"
        class="mb-1.5 text-[11px] font-extrabold tracking-[0.22em] text-brand uppercase"
      >
        {{ kicker }}
      </p>
      <h1
        class="font-display text-[30px] leading-[1.1] font-semibold tracking-tight uppercase sm:text-[34px]"
      >
        {{ title }}
      </h1>
      <p v-if="sub" class="mt-2 max-w-2xl text-[13.5px] text-sub">{{ sub }}</p>
    </div>
    <slot />
  </div>
</template>
