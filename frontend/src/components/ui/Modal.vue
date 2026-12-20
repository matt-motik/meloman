<script setup lang="ts">
import { onBeforeUnmount, watch } from 'vue'
import { X } from 'lucide-vue-next'

withDefaults(defineProps<{ title: string; width?: string }>(), { width: 'max-w-lg' })
const open = defineModel<boolean>({ required: true })

function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') open.value = false
}

watch(
  open,
  (isOpen) => {
    if (isOpen) window.addEventListener('keydown', onKey)
    else window.removeEventListener('keydown', onKey)
  },
  { immediate: true },
)
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="open" class="fixed inset-0 z-50 flex items-center justify-center p-4">
        <div class="absolute inset-0 bg-ink/45 backdrop-blur-[2px]" @click="open = false" />
        <Transition name="pop" appear>
          <div
            v-if="open"
            role="dialog"
            aria-modal="true"
            :aria-label="title"
            :class="[
              'relative w-full rounded-lg border border-line2 bg-card shadow-[0_30px_80px_-20px_rgba(23,21,15,0.5)]',
              width,
            ]"
          >
            <div class="flex items-center justify-between border-b border-line px-5 py-3.5">
              <h3 class="font-display text-[14px] font-semibold tracking-[0.08em] uppercase">
                {{ title }}
              </h3>
              <button
                type="button"
                aria-label="Закрыть"
                class="text-mut transition-colors hover:text-ink"
                @click="open = false"
              >
                <X :size="17" />
              </button>
            </div>
            <div class="max-h-[75dvh] overflow-y-auto p-5"><slot /></div>
            <div
              v-if="$slots.footer"
              class="flex justify-end gap-2 border-t border-line px-5 py-3.5"
            >
              <slot name="footer" />
            </div>
          </div>
        </Transition>
      </div>
    </Transition>
  </Teleport>
</template>
