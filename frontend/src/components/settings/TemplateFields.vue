<script setup lang="ts">
import { nextTick, ref } from 'vue'

import Field from '@/components/ui/Field.vue'

defineProps<{ error?: string[] }>()
const model = defineModel<string>({ required: true })

const TOKENS = [
  '{artist}',
  '{album}',
  '{year}',
  '{edition}',
  '{quality}',
  '{genre}',
  '{disc}',
  '{track}',
  '{title}',
]
const input = ref<HTMLInputElement>()

// Подстановка встаёт туда, где стоял курсор
async function insert(token: string) {
  const el = input.value
  const from = el?.selectionStart ?? model.value.length
  const to = el?.selectionEnd ?? from
  model.value = model.value.slice(0, from) + token + model.value.slice(to)
  await nextTick()
  el?.focus()
  el?.setSelectionRange(from + token.length, from + token.length)
}
</script>

<template>
  <Field label="Шаблон" :error="error">
    <input ref="input" v-model="model" class="input font-mono text-[13px]" />
  </Field>
  <div class="flex flex-wrap items-center gap-1.5">
    <span class="mr-0.5 text-[12px] font-semibold text-mut-ink">Подстановки:</span>
    <button
      v-for="token in TOKENS"
      :key="token"
      type="button"
      class="h-[26px] rounded border border-line2 bg-soft px-2 font-mono text-[12px] transition-colors hover:border-faint disabled:opacity-40"
      @click="insert(token)"
    >
      {{ token }}
    </button>
  </div>
  <p class="text-[12px] text-mut-ink">
    {track:02} — номер с нулём впереди. Пустая подстановка убирается вместе со скобками вокруг неё.
  </p>
</template>
