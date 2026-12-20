<script setup lang="ts">
import { ref, watch } from 'vue'

import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import Modal from '@/components/ui/Modal.vue'

const open = defineModel<boolean>({ required: true })

const auth = useAuthStore()
const toasts = useToastsStore()

const oldPassword = ref('')
const newPassword = ref('')
const repeat = ref('')
const errors = ref<Record<string, string[]>>({})
const busy = ref(false)

watch(open, (isOpen) => {
  if (!isOpen) return
  oldPassword.value = newPassword.value = repeat.value = ''
  errors.value = {}
})

async function submit() {
  if (newPassword.value !== repeat.value) {
    errors.value = { repeat: ['Пароли не совпадают'] }
    return
  }
  busy.value = true
  errors.value = {}
  try {
    await auth.changePassword(oldPassword.value, newPassword.value)
    open.value = false
    toasts.ok('Пароль изменён')
  } catch (error) {
    if (error instanceof ApiError && error.status === 400) errors.value = error.fields
    else toasts.apiError(error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Modal v-model="open" title="Сменить пароль" width="max-w-md">
    <form id="change-password" class="flex flex-col gap-4" @submit.prevent="submit">
      <Field label="Текущий пароль" :error="errors.old_password">
        <input
          v-model="oldPassword"
          type="password"
          class="input"
          autocomplete="current-password"
          required
        />
      </Field>
      <Field label="Новый пароль" :error="errors.new_password">
        <input
          v-model="newPassword"
          type="password"
          class="input"
          autocomplete="new-password"
          required
        />
      </Field>
      <Field label="Новый пароль ещё раз" :error="errors.repeat">
        <input
          v-model="repeat"
          type="password"
          class="input"
          autocomplete="new-password"
          required
        />
      </Field>
    </form>
    <template #footer>
      <Btn @click="open = false">Отмена</Btn>
      <Btn type="submit" form="change-password" variant="primary" :loading="busy">Сменить</Btn>
    </template>
  </Modal>
</template>
