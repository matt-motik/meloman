<script setup lang="ts">
import { CircleAlert, CircleCheck, Info, X } from 'lucide-vue-next'

import { useToastsStore } from '@/stores/toasts'

const toasts = useToastsStore()

const bars = { ok: 'border-l-ok', err: 'border-l-err', info: 'border-l-info' }
const icons = { ok: CircleCheck, err: CircleAlert, info: Info }
const iconColors = { ok: 'text-ok', err: 'text-err', info: 'text-info' }
</script>

<template>
  <Teleport to="body">
    <TransitionGroup
      name="toast"
      tag="div"
      class="fixed right-4 bottom-36 z-[60] flex w-[330px] max-w-[calc(100vw-2rem)] flex-col gap-2 md:bottom-24"
      aria-live="polite"
    >
      <div
        v-for="toast in toasts.items"
        :key="toast.id"
        :class="[
          'toastin flex items-start gap-2.5 rounded-md border border-l-[3px] border-line2 bg-card px-3.5 py-3 shadow-[0_16px_40px_-16px_rgba(23,21,15,0.35)]',
          bars[toast.kind],
        ]"
      >
        <component
          :is="icons[toast.kind]"
          :size="17"
          :class="['mt-px shrink-0', iconColors[toast.kind]]"
        />
        <p class="flex-1 text-[13px] leading-snug font-bold text-ink">{{ toast.text }}</p>
        <button
          type="button"
          aria-label="Закрыть"
          class="text-faint transition-colors hover:text-ink"
          @click="toasts.drop(toast.id)"
        >
          <X :size="14" />
        </button>
      </div>
    </TransitionGroup>
  </Teleport>
</template>
