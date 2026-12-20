<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import {
  chosenValue,
  fileValue,
  selectedOf,
  useCandidateCtx,
  type FieldName,
  type Proposal,
} from './useCandidate'

// Одно поле: чипы вариантов «значение · источник · достоверность», «как в файле» и своё значение
const props = defineProps<{
  label: string
  field: FieldName
  proposals: Proposal[]
  track?: number
  invalid?: boolean
}>()

const ctx = useCandidateCtx()
const current = computed(() => chosenValue(props.proposals))
const file = computed(() => fileValue(props.proposals))
const own = ref(current.value)
const bad = ref(false)
watch(current, (value) => (own.value = value))

const choose = (choice: { proposal?: number; as_is?: boolean; value?: string }) =>
  ctx.save({ fields: [{ field: props.field, track: props.track, ...choice }] })

async function commit() {
  const value = own.value.trim()
  if (!value) own.value = current.value
  else if (value !== current.value) bad.value = !(await choose({ value }))
}

const chip =
  'inline-flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-left text-[13px] font-bold transition-colors disabled:pointer-events-none'
const on = 'border-brand bg-brand text-white'
const off = 'border-line2 bg-card text-ink hover:border-faint'
</script>

<template>
  <div class="flex min-w-0 flex-col gap-2">
    <div class="flex items-baseline justify-between gap-2">
      <span class="text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
        {{ label }}
      </span>
      <span v-if="file" class="truncate text-[12px] text-mut-ink">в файле: {{ file }}</span>
    </div>
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="p in proposals"
        :key="p.id"
        type="button"
        :aria-pressed="!!p.is_selected"
        :disabled="!ctx.editable"
        :class="[chip, p.is_selected ? on : off]"
        @click="choose({ proposal: p.id })"
      >
        {{ p.proposed_value }}
        <span
          :class="['text-[11.5px] font-medium', p.is_selected ? 'text-white/90' : 'text-mut-ink']"
        >
          {{ p.source_display }} · {{ p.confidence }}
        </span>
      </button>
      <button
        type="button"
        :aria-pressed="!selectedOf(proposals)"
        :disabled="!ctx.editable"
        :class="[chip, !selectedOf(proposals) ? on : off]"
        @click="choose({ as_is: true })"
      >
        как в файле
      </button>
    </div>
    <input
      v-if="ctx.editable"
      v-model="own"
      class="input"
      :aria-label="label"
      :aria-invalid="bad || invalid || undefined"
      @input="bad = false"
      @change="commit"
    />
  </div>
</template>
