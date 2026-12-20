<script setup lang="ts">
import { ref, watch } from 'vue'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import Modal from '@/components/ui/Modal.vue'
import { useFieldErrors } from '@/composables/useFieldErrors'
import { useToastsStore } from '@/stores/toasts'

const props = defineProps<{ artist: components['schemas']['Artist'] | null }>()
const open = defineModel<boolean>({ required: true })
const emit = defineEmits<{ saved: [] }>()

const toasts = useToastsStore()
const { errors, clear, fail } = useFieldErrors()
const form = ref({ name: '', disambiguation: '', sort_name: '' })
const busy = ref(false)

watch(open, (isOpen) => {
  if (!isOpen) return
  clear()
  const { name = '', disambiguation = '', sort_name = '' } = props.artist ?? {}
  form.value = { name, disambiguation, sort_name }
})

async function submit() {
  busy.value = true
  clear()
  try {
    if (props.artist) await api.patch(`artists/${props.artist.id}`, form.value)
    else await api.post('artists', form.value)
    toasts.ok(props.artist ? 'Исполнитель изменён' : 'Исполнитель добавлен')
    open.value = false
    emit('saved')
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Modal v-model="open" :title="artist ? 'Изменить исполнителя' : 'Новый исполнитель'">
    <form id="artist-form" class="flex flex-col gap-4" @submit.prevent="submit">
      <Alert v-if="errors.non_field_errors">
        <p v-for="text in errors.non_field_errors" :key="text">{{ text }}</p>
      </Alert>
      <Field label="Имя" :error="errors.name">
        <input v-model="form.name" class="input" required />
      </Field>
      <Field
        label="Уточнение"
        :error="errors.disambiguation"
        hint="Для одноимённых, например «японская группа»"
      >
        <input v-model="form.disambiguation" class="input" />
      </Field>
      <Field
        label="Имя для сортировки"
        :error="errors.sort_name"
        hint="Например, «Beatles, The». Пусто — сортировка по имени"
      >
        <input v-model="form.sort_name" class="input" />
      </Field>
      <p v-if="artist" class="text-[12.5px] text-mut-ink">
        Если сменить имя, папки и теги его альбомов обновятся в фоне.
      </p>
    </form>
    <template #footer>
      <Btn @click="open = false">Отмена</Btn>
      <Btn type="submit" form="artist-form" variant="primary" :loading="busy">Сохранить</Btn>
    </template>
  </Modal>
</template>
