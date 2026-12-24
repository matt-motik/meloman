<script setup lang="ts">
import { ref, watch } from 'vue'
import { X } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import Field from '@/components/ui/Field.vue'
import Modal from '@/components/ui/Modal.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useFieldErrors } from '@/composables/useFieldErrors'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { formatDate } from '@/utils/format'
import RightsFields from './RightsFields.vue'

type User = components['schemas']['User']

// user = null — создание нового
const props = defineProps<{
  user: User | null
  roles: string[]
  permissions: components['schemas']['Permission'][]
}>()
const emit = defineEmits<{ saved: [user: User]; close: [] }>()

const auth = useAuthStore()
const toasts = useToastsStore()
const { confirm } = useConfirm()
const { errors, clear, fail } = useFieldErrors()
const pw = useFieldErrors()

const form = ref({ username: '', password: '', first_name: '', email: '' })
const picked = ref<string[]>([])
const extra = ref<string[]>([])
const busy = ref(false)
const passwordOpen = ref(false)
const newPassword = ref('')

watch(
  () => props.user,
  (user) => {
    clear()
    form.value = {
      username: '',
      password: '',
      first_name: user?.first_name ?? '',
      email: user?.email ?? '',
    }
    picked.value = [...(user?.roles ?? [])]
    extra.value = [...(user?.extra_permissions ?? [])]
  },
  { immediate: true },
)

async function save() {
  busy.value = true
  clear()
  const body = {
    first_name: form.value.first_name,
    email: form.value.email,
    roles: picked.value,
    extra_permissions: extra.value,
  }
  try {
    const saved = props.user
      ? await api.patch<User>(`users/${props.user.id}`, body)
      : await api.post<User>('users', {
          ...body,
          username: form.value.username,
          password: form.value.password,
        })
    toasts.ok(props.user ? 'Изменения сохранены' : `Пользователь ${saved.username} создан`)
    emit('saved', saved)
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function toggleBlock() {
  const user = props.user
  if (!user) return
  const block = user.is_active
  if (
    block &&
    !(await confirm({
      title: `Заблокировать ${user.username}?`,
      text: 'Он больше не сможет войти, а его открытые сессии закроются.',
      confirmLabel: 'Заблокировать',
      danger: true,
    }))
  )
    return
  try {
    emit('saved', await api.post<User>(`users/${user.id}/${block ? 'block' : 'unblock'}`))
    toasts.ok(block ? 'Пользователь заблокирован' : 'Пользователь разблокирован')
  } catch (error) {
    toasts.apiError(error)
  }
}

async function setPassword() {
  busy.value = true
  pw.clear()
  try {
    await api.post(`users/${props.user?.id}/password`, { password: newPassword.value })
    toasts.ok('Пароль задан')
    passwordOpen.value = false
    newPassword.value = ''
  } catch (error) {
    pw.fail(error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Card class="flex flex-col gap-4 p-5">
    <div class="flex items-start justify-between gap-3">
      <div>
        <h2 class="font-display text-[18px] font-semibold tracking-[0.06em] uppercase">
          {{ user?.username ?? 'Новый пользователь' }}
        </h2>
        <span v-if="user" class="text-[12.5px] text-mut-ink">
          в Meloman с {{ formatDate(user.date_joined) }}
        </span>
      </div>
      <Btn variant="subtle" size="sm" :icon="X" aria-label="Закрыть" @click="emit('close')" />
    </div>

    <form class="flex flex-col gap-4" @submit.prevent="save">
      <Alert v-if="errors.non_field_errors">{{ errors.non_field_errors.join(' ') }}</Alert>
      <template v-if="!user">
        <Field label="Логин" :error="errors.username">
          <input v-model="form.username" class="input" autocomplete="off" required />
        </Field>
        <Field label="Пароль" :error="errors.password">
          <input
            v-model="form.password"
            type="password"
            class="input"
            autocomplete="new-password"
            required
          />
        </Field>
      </template>
      <div class="grid grid-cols-2 gap-2.5">
        <Field label="Имя" :error="errors.first_name">
          <input v-model="form.first_name" class="input" />
        </Field>
        <Field label="Почта" :error="errors.email">
          <input v-model="form.email" type="email" class="input" placeholder="Необязательно" />
        </Field>
      </div>
      <RightsFields
        v-model:roles="picked"
        v-model:extra="extra"
        :all-roles="roles"
        :permissions="permissions"
        :errors="errors"
      />
      <div class="flex flex-wrap gap-2.5">
        <Btn type="submit" variant="primary" :loading="busy">
          {{ user ? 'Сохранить' : 'Создать' }}
        </Btn>
        <template v-if="user">
          <Btn @click="passwordOpen = true">Задать пароль</Btn>
          <Btn v-if="!user.is_active" @click="toggleBlock">Разблокировать</Btn>
          <Btn v-else-if="user.id !== auth.user?.id" variant="danger" @click="toggleBlock">
            Заблокировать
          </Btn>
        </template>
      </div>
    </form>

    <Modal v-model="passwordOpen" :title="`Новый пароль: ${user?.username}`" width="max-w-md">
      <form id="set-password" @submit.prevent="setPassword">
        <Field label="Новый пароль" :error="pw.errors.value.password">
          <input
            v-model="newPassword"
            type="password"
            class="input"
            autocomplete="new-password"
            required
          />
        </Field>
      </form>
      <template #footer>
        <Btn @click="passwordOpen = false">Отмена</Btn>
        <Btn type="submit" form="set-password" variant="primary" :loading="busy">Задать</Btn>
      </template>
    </Modal>
  </Card>
</template>
