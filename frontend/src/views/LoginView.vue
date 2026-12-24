<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import Logo from '@/components/ui/Logo.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const error = ref('')
const failures = ref(0)
const busy = ref(false)

// Возвращаем туда, откуда пользователя отправили на вход, но только внутри приложения
function nextPath(): string {
  const next = route.query.next
  return typeof next === 'string' && next.startsWith('/') && !next.startsWith('//') ? next : '/'
}

function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Не удалось войти'
  if (e.status === 401) return 'Неверный логин или пароль'
  if (e.status === 429) return 'Слишком много попыток, подождите минуту'
  return e.detail
}

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await auth.login(username.value.trim(), password.value)
    router.replace(nextPath())
  } catch (e) {
    error.value = errorText(e)
    failures.value++
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div
    class="min-h-app grid grid-rows-[auto_1fr] bg-bg text-ink lg:grid-cols-[1.1fr_1fr] lg:grid-rows-1"
  >
    <section
      class="flex flex-col justify-between gap-8 bg-brand p-6 text-white sm:p-12 lg:min-h-app lg:gap-10 lg:px-16 lg:py-14"
    >
      <div class="flex items-center gap-3.5">
        <Logo :size="44" inverse />
        <div>
          <p
            class="font-display text-[22px] leading-none font-semibold tracking-[0.14em] uppercase"
          >
            Meloman
          </p>
          <p
            class="mt-1.5 text-[10px] leading-none font-bold tracking-[0.34em] uppercase opacity-85"
          >
            музыкальная коллекция
          </p>
        </div>
      </div>
      <div class="flex max-w-lg flex-col gap-5">
        <h2
          class="font-display text-[40px] leading-[1.02] font-semibold tracking-[0.01em] uppercase sm:text-[48px] lg:text-[58px]"
        >
          Скачал.<br />Разобрал.<br />Играет.
        </h2>
        <p class="hidden text-base leading-relaxed opacity-95 sm:block">
          Порядок в lossless-коллекции на домашнем NAS. Новая музыка попадает во «Входящие», вы
          проверяете теги и исполнителя, Meloman раскладывает альбом в коллекцию, и он сразу
          появляется на стримере.
        </p>
      </div>
      <p class="hidden font-mono text-[13px] font-medium opacity-90 sm:block">
        Входящие → Разбор → Коллекция → Стример
      </p>
    </section>

    <section class="flex items-center justify-center px-6 py-10 sm:py-12">
      <form class="flex w-full max-w-[380px] flex-col gap-[18px]" @submit.prevent="submit">
        <div>
          <p class="text-[11px] font-extrabold tracking-[0.22em] text-brand uppercase">Meloman</p>
          <h1 class="mt-1.5 font-display text-[34px] leading-[1.1] font-semibold uppercase">
            Вход
          </h1>
        </div>
        <Field label="Логин">
          <input
            v-model="username"
            type="text"
            class="input h-11 text-[15px]"
            autocomplete="username"
            autocapitalize="none"
            spellcheck="false"
            required
            autofocus
          />
        </Field>
        <Field label="Пароль">
          <input
            v-model="password"
            type="password"
            class="input h-11 text-[15px]"
            autocomplete="current-password"
            required
          />
        </Field>
        <Alert v-if="error" :key="failures" class="shake">{{ error }}</Alert>
        <Btn
          type="submit"
          variant="primary"
          size="lg"
          block
          :loading="busy"
          class="h-[46px] tracking-[0.1em] uppercase"
        >
          Войти
        </Btn>
        <p class="text-[13px] leading-normal text-mut-ink">
          Учётные записи создаёт владелец, открытой регистрации нет.
        </p>
      </form>
    </section>
  </div>
</template>
