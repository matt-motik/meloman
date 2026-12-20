<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterView, useRoute } from 'vue-router'

import { permissions } from '@/router/nav'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import AppHeader from '@/components/AppHeader.vue'
import AppTabBar from '@/components/AppTabBar.vue'
import ChangePasswordModal from '@/components/ChangePasswordModal.vue'
import PlayerBar from '@/components/PlayerBar.vue'
import ConfirmDialog from '@/components/ui/ConfirmDialog.vue'
import Toasts from '@/components/ui/Toasts.vue'

const route = useRoute()
const auth = useAuthStore()
const inbox = useInboxStore()

const passwordOpen = ref(false)
// Пока первая навигация не закончилась, у маршрута нет имени: рисовать нечего
const shell = computed(() => !!route.name && !route.meta.public)

// Счётчик у «Входящих» обновляется при переходах между экранами, без таймеров
watch(
  () => route.path,
  () => {
    if (shell.value && auth.can(permissions.inbox)) inbox.refreshReady()
  },
  { immediate: true },
)
</script>

<template>
  <div v-if="shell" class="min-h-app relative flex flex-col text-ink">
    <div class="bg-ambient pointer-events-none fixed inset-0 z-0" aria-hidden="true" />
    <AppHeader @password="passwordOpen = true" />
    <main class="relative z-10 mx-auto w-full max-w-[1320px] flex-1 px-4 pt-7 pb-8 sm:px-6">
      <RouterView v-slot="{ Component, route: current }">
        <div :key="current.path" class="pagein"><component :is="Component" /></div>
      </RouterView>
    </main>
    <!-- Нижняя полоса: панель плеера над вкладками (на телефоне); в #bottom-actions экран
         может поставить свои кнопки, например «Подтвердить» у кандидата -->
    <div class="sticky bottom-0 z-40">
      <PlayerBar />
      <div id="bottom-actions" />
      <AppTabBar @password="passwordOpen = true" />
    </div>
    <ChangePasswordModal v-model="passwordOpen" />
  </div>
  <RouterView v-else-if="route.meta.public" />
  <ConfirmDialog />
  <Toasts />
</template>
