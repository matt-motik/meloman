<script setup lang="ts">
import { computed } from 'vue'

import { FIELDS } from './labels'

const props = defineProps<{ details: unknown }>()

type Rec = Record<string, unknown>
const isRec = (value: unknown): value is Rec =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'да' : 'нет'
  if (Array.isArray(value)) return value.length ? value.map(show).join(', ') : '—'
  return isRec(value) ? JSON.stringify(value) : String(value)
}

const label = (key: string) => FIELDS[key] ?? key

// Подробности бывают трёх видов: {before, after} по полям, одно поле {field, before, after}
// и просто пары «ключ — значение»
const diff = computed<[string, string, string][] | null>(() => {
  const d = isRec(props.details) ? props.details : {}
  if (isRec(d.before) && isRec(d.after)) {
    const { before, after } = d
    const keys = new Set([...Object.keys(before), ...Object.keys(after)])
    return [...keys].map((key) => [label(key), show(before[key]), show(after[key])])
  }
  if (typeof d.field === 'string' && 'before' in d && 'after' in d) {
    return [[label(d.field), show(d.before), show(d.after)]]
  }
  return null
})
const pairs = computed(() =>
  Object.entries(isRec(props.details) ? props.details : {}).map(
    ([key, value]) => [label(key), show(value)] as const,
  ),
)

const row = 'grid gap-x-3 px-2.5 py-1.5 [&:not(:first-child)]:border-t border-line '
const cols2 = row + 'grid-cols-[90px_minmax(0,1fr)] md:grid-cols-[120px_minmax(0,1fr)]'
const cols3 =
  row + 'grid-cols-[90px_repeat(2,minmax(0,1fr))] md:grid-cols-[120px_repeat(2,minmax(0,1fr))]'
</script>

<template>
  <div class="overflow-hidden rounded-lg border border-line text-[12.5px]">
    <template v-if="diff">
      <div :class="[cols3, 'bg-soft font-extrabold text-mut-ink']">
        <span>Поле</span><span>Было</span><span>Стало</span>
      </div>
      <div v-for="[name, before, after] in diff" :key="name" :class="cols3">
        <span class="font-semibold text-mut-ink">{{ name }}</span>
        <span class="font-mono break-words text-err-ink line-through">{{ before }}</span>
        <span class="font-mono font-medium break-words text-ok-ink">{{ after }}</span>
      </div>
    </template>
    <div v-for="[name, value] in diff ? [] : pairs" :key="name" :class="cols2">
      <span class="font-semibold text-mut-ink">{{ name }}</span>
      <span class="font-mono break-all">{{ value }}</span>
    </div>
  </div>
</template>
