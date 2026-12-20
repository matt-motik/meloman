<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { Ellipsis } from 'lucide-vue-next'

import { navItems, isActive } from '@/router/nav'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import MoreSheet from './MoreSheet.vue'

defineEmits<{ password: [] }>()

const route = useRoute()
const auth = useAuthStore()
const inbox = useInboxStore()

const allowed = computed(() => navItems.filter((item) => auth.can(item.permission)))
const main = computed(() => allowed.value.filter((item) => !item.more))
const more = computed(() => allowed.value.filter((item) => item.more))
const moreOpen = ref(false)
const moreActive = computed(() => moreOpen.value || more.value.some((i) => isActive(i, route.path)))

const tab =
  'relative flex min-w-0 flex-1 flex-col items-center justify-center gap-1 text-[10px] font-bold transition-colors'
</script>

<template>
  <nav
    v-if="!route.meta.hideTabs"
    aria-label="Разделы"
    class="flex h-16 border-t border-line bg-card md:hidden"
  >
    <RouterLink
      v-for="item in main"
      :key="item.to"
      :to="item.to"
      :class="[tab, isActive(item, route.path) ? 'text-brand-ink' : 'text-mut-ink']"
    >
      <component :is="item.icon" :size="22" />
      <span class="max-w-full truncate px-1">{{ item.label }}</span>
      <span
        v-if="item.to === '/inbox' && inbox.ready > 0"
        class="absolute top-2 left-1/2 ml-1.5 h-4 min-w-4 rounded-full bg-brand px-1 text-center text-[9.5px] leading-4 font-extrabold text-white"
      >
        {{ inbox.ready }}
      </span>
    </RouterLink>
    <button
      type="button"
      :class="[tab, moreActive ? 'text-brand-ink' : 'text-mut-ink']"
      aria-haspopup="dialog"
      @click="moreOpen = true"
    >
      <Ellipsis :size="22" />
      Ещё
    </button>
  </nav>
  <MoreSheet v-model="moreOpen" :items="more" @password="$emit('password')" />
</template>
