<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { navItems, isActive } from '@/router/nav'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import Logo from '@/components/ui/Logo.vue'
import UserMenu from './UserMenu.vue'

defineEmits<{ password: [] }>()

const route = useRoute()
const auth = useAuthStore()
const inbox = useInboxStore()

const tabs = computed(() => navItems.filter((item) => auth.can(item.permission)))
</script>

<template>
  <header class="sticky top-0 z-40 border-b border-line bg-card/95 backdrop-blur-md">
    <div
      class="mx-auto flex h-14 max-w-[1320px] items-center gap-4 px-4 sm:px-6 md:h-16 md:gap-3 lg:gap-6"
    >
      <RouterLink to="/" class="flex shrink-0 items-center gap-2.5 text-ink">
        <Logo :size="32" />
        <span
          class="font-display text-[17px] leading-none font-semibold tracking-[0.14em] uppercase md:max-lg:hidden"
        >
          Meloman
        </span>
      </RouterLink>

      <nav
        aria-label="Разделы"
        class="hidden h-16 min-w-0 flex-1 items-stretch gap-0.5 overflow-x-auto [scrollbar-width:none] md:flex"
      >
        <RouterLink
          v-for="item in tabs"
          :key="item.to"
          :to="item.to"
          :class="[
            'flex items-center gap-1.5 border-t-[3px] border-b-[3px] border-t-transparent px-1.5 font-display text-[12px] font-medium tracking-[0.04em] lg:px-2.5 lg:text-[13px] lg:tracking-[0.08em] whitespace-nowrap uppercase transition-colors',
            isActive(item, route.path)
              ? 'border-b-brand text-ink'
              : 'border-b-transparent text-mut-ink hover:text-ink',
          ]"
        >
          {{ item.label }}
          <span
            v-if="item.to === '/inbox' && inbox.ready > 0"
            class="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-brand px-[5px] font-body text-[10px] font-extrabold tracking-normal text-white"
          >
            {{ inbox.ready }}
          </span>
        </RouterLink>
      </nav>

      <div class="ml-auto md:ml-0"><UserMenu @password="$emit('password')" /></div>
    </div>
  </header>
</template>
