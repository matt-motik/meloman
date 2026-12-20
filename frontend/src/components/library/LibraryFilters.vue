<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Search } from 'lucide-vue-next'

import type { components } from '@/api/schema'

const props = defineProps<{
  query: Record<string, string>
  artists: components['schemas']['Artist'][]
  genres: string[]
}>()
const emit = defineEmits<{ change: [patch: Record<string, string>] }>()

const formats = [
  'flac',
  'alac',
  'wav',
  'aiff',
  'ape',
  'wv',
  'dsf',
  'dff',
  'mp3',
  'aac',
  'ogg',
  'opus',
]
const sorts = [
  ['title', 'По названию'],
  ['-year', 'Год: сначала новые'],
  ['year', 'Год: сначала старые'],
  ['-created_at', 'Недавно добавленные'],
]
// Ключ запроса, подпись пустого значения и варианты; без вариантов — поле для года
const filters = computed<[string, string, string[][] | null][]>(() => [
  ['artist', 'Все исполнители', props.artists.map((a) => [String(a.id), a.name])],
  ['genre', 'Все жанры', props.genres.map((g) => [g, g])],
  ['year', 'Год', null],
  ['audio_format', 'Все форматы', formats.map((f) => [f, f.toUpperCase()])],
  ['ordering', 'По исполнителю', sorts],
])

const search = ref(props.query.search ?? '')
watch(
  () => props.query.search,
  (value) => (search.value = value ?? ''),
)
let timer: number | undefined
function typing() {
  clearTimeout(timer)
  timer = window.setTimeout(() => emit('change', { search: search.value.trim() }), 300)
}
onBeforeUnmount(() => clearTimeout(timer))

const pick = (key: string, event: Event) =>
  emit('change', { [key]: (event.target as HTMLInputElement).value })
// На телефоне фильтры выглядят как чипы; включённый выделен оранжевым
const chip = (key: string) => [
  'input h-8 w-auto shrink-0 rounded-full text-[12.5px] font-bold md:h-10 md:rounded-md md:text-sm',
  props.query[key] && 'border-brand bg-brand/10',
]
</script>

<template>
  <div class="space-y-2.5">
    <label class="relative block">
      <Search :size="16" class="pointer-events-none absolute top-3 left-3 text-mut" />
      <input
        v-model="search"
        type="search"
        class="input pl-9"
        aria-label="Поиск"
        placeholder="Альбом, исполнитель или трек"
        @input="typing"
      />
    </label>
    <div class="flex items-center gap-1.5 max-md:hscroll md:flex-wrap md:gap-2.5">
      <template v-for="[key, empty, options] in filters" :key="key">
        <input
          v-if="!options"
          :value="query[key] ?? ''"
          type="number"
          :class="[chip(key), 'w-24!']"
          :aria-label="empty"
          :placeholder="empty"
          @change="pick(key, $event)"
        />
        <select
          v-else
          :value="query[key] ?? ''"
          :class="chip(key)"
          :aria-label="empty"
          @change="pick(key, $event)"
        >
          <option value="">{{ empty }}</option>
          <option v-for="[value, label] in options" :key="value" :value="value">{{ label }}</option>
        </select>
      </template>
    </div>
  </div>
</template>
