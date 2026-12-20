<script setup lang="ts">
import { useRouter } from 'vue-router'
import { Lock } from 'lucide-vue-next'

import { useAuthStore } from '@/stores/auth'
import Btn from '@/components/ui/Btn.vue'
import EmptyState from '@/components/ui/EmptyState.vue'

const auth = useAuthStore()
const router = useRouter()

async function logout() {
  await auth.logout()
  router.replace({ name: 'login' })
}
</script>

<template>
  <EmptyState
    title="Нет доступных разделов"
    text="Для вашей учётной записи не выдано ни одного права на просмотр. Обратитесь к владельцу коллекции."
    :icon="Lock"
  >
    <Btn @click="logout">Выйти</Btn>
  </EmptyState>
</template>
