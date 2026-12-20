<script setup lang="ts">
import { onBeforeUnmount, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { isActive, type NavItem } from '@/router/nav'
import { useAuthStore } from '@/stores/auth'
import UserActions from './UserActions.vue'

defineProps<{ items: NavItem[] }>()
defineEmits<{ password: [] }>()
const open = defineModel<boolean>({ required: true })

const route = useRoute()
const auth = useAuthStore()

function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') open.value = false
}
watch(open, (isOpen) => {
  if (isOpen) window.addEventListener('keydown', onKey)
  else window.removeEventListener('keydown', onKey)
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="open" class="fixed inset-0 z-50 bg-ink/40 md:hidden" @click="open = false" />
    </Transition>
    <Transition name="sheet">
      <div
        v-if="open"
        role="dialog"
        aria-label="Ещё"
        class="fixed inset-x-0 bottom-16 z-50 max-h-[calc(100dvh-4rem)] overflow-y-auto rounded-t-2xl border-t border-line2 bg-card shadow-[0_-20px_50px_-20px_rgba(23,21,15,0.35)] md:hidden"
      >
        <div class="flex items-center gap-3 px-4 pt-4 pb-3">
          <span
            class="flex h-10 w-10 items-center justify-center rounded-full bg-ink text-[14px] font-extrabold text-white uppercase"
          >
            {{ auth.displayName.slice(0, 1) }}
          </span>
          <div class="min-w-0">
            <p class="truncate text-[15px] font-bold">{{ auth.displayName }}</p>
            <p class="truncate text-[12px] text-mut-ink">
              {{ auth.user?.roles.join(', ') || 'без роли' }}
            </p>
          </div>
        </div>
        <div v-if="items.length" class="border-t border-line py-1">
          <RouterLink
            v-for="item in items"
            :key="item.to"
            :to="item.to"
            :class="[
              'flex items-center gap-3 px-4 py-3 text-[14px] font-semibold transition-colors hover:bg-soft',
              isActive(item, route.path) ? 'text-brand-ink' : 'text-sub',
            ]"
            @click="open = false"
          >
            <component :is="item.icon" :size="17" class="text-mut" /> {{ item.label }}
          </RouterLink>
        </div>
        <div class="border-t border-line py-1">
          <UserActions @password="$emit('password')" @done="open = false" />
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
