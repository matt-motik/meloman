<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  label: string
  // Состояние папки на диске по сохранённому пути
  state?: { exists: boolean; writable: boolean }
  changed?: boolean
  error?: string[]
}>()
const model = defineModel<string>({ required: true })

const status = computed<[string, boolean]>(() => {
  if (props.changed || !props.state) return ['проверим после сохранения', true]
  if (!props.state.exists) return ['папки нет', false]
  if (!props.state.writable) return ['есть · только чтение', false]
  return ['есть · запись разрешена', true]
})
</script>

<template>
  <label :class="['flex flex-col gap-1.5', error?.length && 'field-invalid']">
    <span class="flex justify-between gap-2">
      <span class="text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
        {{ label }}
      </span>
      <span :class="['text-[12px] font-bold', status[1] ? 'text-ok-ink' : 'text-err-ink']">
        {{ status[0] }}
      </span>
    </span>
    <input v-model="model" class="input font-mono text-[13.5px]" :aria-invalid="!status[1]" />
    <span v-if="error?.length" class="text-[12px] font-bold text-err-ink" role="alert">
      {{ error.join(' ') }}
    </span>
  </label>
</template>
