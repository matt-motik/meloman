<script setup lang="ts">
import type { Component } from 'vue'
import { Inbox } from 'lucide-vue-next'

defineProps<{ title: string; text?: string; icon?: Component }>()
</script>

<template>
  <div class="flex flex-col items-center justify-center px-4 py-16 text-center">
    <div
      class="mb-4 flex h-14 w-14 items-center justify-center rounded-full border border-line2 bg-card text-faint"
    >
      <component :is="icon ?? Inbox" :size="24" />
    </div>
    <p class="mb-1 font-display text-[15px] font-semibold tracking-wide uppercase">{{ title }}</p>
    <p v-if="text" class="mb-4 max-w-sm text-[13px] text-mut-ink">{{ text }}</p>
    <slot />
  </div>
</template>
