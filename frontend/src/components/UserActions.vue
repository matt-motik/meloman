<script setup lang="ts">
import { useRouter } from 'vue-router'
import { BookOpen, KeyRound, LogOut, ShieldCheck } from 'lucide-vue-next'

import { useAuthStore } from '@/stores/auth'

const emit = defineEmits<{ password: []; done: [] }>()

const auth = useAuthStore()
const router = useRouter()

const row =
  'flex w-full items-center gap-3 px-4 py-3 text-left text-[14px] font-semibold text-sub transition-colors hover:bg-soft hover:text-ink md:py-2.5'

function changePassword() {
  emit('password')
  emit('done')
}

async function logout() {
  emit('done')
  await auth.logout()
  router.replace({ name: 'login' })
}
</script>

<template>
  <button type="button" :class="row" @click="changePassword">
    <KeyRound :size="17" class="text-mut" /> Сменить пароль
  </button>
  <a
    v-if="auth.user?.is_staff"
    href="/admin/"
    target="_blank"
    rel="noopener"
    :class="row"
    @click="emit('done')"
  >
    <ShieldCheck :size="17" class="text-mut" /> Django Admin
  </a>
  <a href="/api/docs/" target="_blank" rel="noopener" :class="row" @click="emit('done')">
    <BookOpen :size="17" class="text-mut" /> Документация API
  </a>
  <button type="button" :class="[row, 'hover:text-err-ink']" @click="logout">
    <LogOut :size="17" class="text-mut" /> Выйти
  </button>
</template>
