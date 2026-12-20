<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import { api, ApiError } from '@/api/client'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import Modal from '@/components/ui/Modal.vue'
import { useToastsStore } from '@/stores/toasts'

export interface ReportTarget {
  album?: number
  track?: number
  label: string
}

const props = defineProps<{ target: ReportTarget | null }>()
const emit = defineEmits<{ close: [] }>()
const toasts = useToastsStore()

const open = computed({
  get: () => !!props.target,
  set: (value) => !value && emit('close'),
})
const description = ref('')
const error = ref<string[]>([])
const sending = ref(false)
watch(open, () => {
  description.value = ''
  error.value = []
})

async function send() {
  if (!props.target) return
  const { album, track } = props.target
  sending.value = true
  error.value = []
  try {
    await api.post('reports', { album, track, description: description.value.trim() })
    toasts.ok('Сообщение отправлено, спасибо')
    emit('close')
  } catch (e) {
    const fields = e instanceof ApiError ? e.fields : {}
    error.value = fields.description ?? fields.non_field_errors ?? []
    if (!error.value.length) toasts.apiError(e)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <Modal v-model="open" title="Сообщить об ошибке" width="max-w-md">
    <p class="mb-3 truncate text-sm font-bold">«{{ target?.label }}»</p>
    <Field
      label="Что не так"
      :error="error"
      hint="Неверный год, опечатка в названии — редактор исправит"
    >
      <textarea v-model="description" class="input" rows="4" />
    </Field>
    <template #footer>
      <Btn @click="open = false">Отмена</Btn>
      <Btn variant="primary" :loading="sending" :disabled="!description.trim()" @click="send">
        Отправить
      </Btn>
    </template>
  </Modal>
</template>
