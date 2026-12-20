<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'

import { useAuthStore } from '@/stores/auth'
import UserActions from './UserActions.vue'

defineEmits<{ password: [] }>()

const auth = useAuthStore()
const open = ref(false)
const root = ref<HTMLElement | null>(null)

function onPointerDown(event: PointerEvent) {
  if (root.value && !root.value.contains(event.target as Node)) open.value = false
}
function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') open.value = false
}

watch(open, (isOpen) => {
  if (isOpen) {
    window.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('keydown', onKey)
  } else {
    window.removeEventListener('pointerdown', onPointerDown)
    window.removeEventListener('keydown', onKey)
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', onPointerDown)
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <div ref="root" class="relative shrink-0">
    <button
      type="button"
      aria-label="Меню пользователя"
      aria-haspopup="menu"
      :aria-expanded="open"
      class="flex h-10 items-center gap-2.5 rounded-full border border-line bg-card pr-2 pl-1 transition-colors hover:border-line2 max-md:h-9 max-md:w-9 max-md:justify-center max-md:border-0 max-md:bg-transparent max-md:p-0"
      @click="open = !open"
    >
      <span
        class="flex h-8 w-8 items-center justify-center rounded-full bg-ink text-[13px] font-extrabold text-white uppercase max-md:h-9 max-md:w-9"
      >
        {{ auth.displayName.slice(0, 1) }}
      </span>
      <span class="hidden flex-col items-start leading-[1.15] xl:flex">
        <span class="max-w-32 truncate text-[13px] font-bold text-ink">{{ auth.displayName }}</span>
        <span class="max-w-32 truncate text-[11px] font-semibold text-mut-ink">
          {{ auth.user?.roles.join(', ') }}
        </span>
      </span>
      <ChevronDown :size="16" class="text-mut-ink max-md:hidden" />
    </button>

    <Transition name="pop">
      <div
        v-if="open"
        role="menu"
        class="absolute top-full right-0 z-50 mt-2 w-64 overflow-hidden rounded-lg border border-line2 bg-card shadow-[0_24px_60px_-16px_rgba(23,21,15,0.3)]"
      >
        <div class="border-b border-line px-4 py-3">
          <p class="truncate text-[14px] font-bold">{{ auth.displayName }}</p>
          <p class="truncate text-[12px] text-mut-ink">
            {{ auth.user?.username }} · {{ auth.user?.roles.join(', ') || 'без роли' }}
          </p>
        </div>
        <UserActions @password="$emit('password')" @done="open = false" />
      </div>
    </Transition>
  </div>
</template>
