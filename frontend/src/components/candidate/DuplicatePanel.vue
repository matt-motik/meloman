<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { components } from '@/api/schema'
import Card from '@/components/ui/Card.vue'
import { useAuthStore } from '@/stores/auth'
import { chosenValue, ofField, useCandidateCtx } from './useCandidate'

type Album = components['schemas']['CollectionAlbum']
type Decision = components['schemas']['DuplicateDecisionEnum']

const ctx = useCandidateCtx()
const auth = useAuthStore()
const c = computed(() => ctx.card)
const albums = computed(() => c.value.collection_albums)

// Решение относится к одному альбому коллекции: по умолчанию к тому, что нашёл разбор
const picked = ref(
  c.value.duplicate_album_id ?? albums.value.find((a) => a.same_release)?.id ?? albums.value[0]?.id,
)
watch(
  () => c.value.duplicate_album_id,
  (id) => id && (picked.value = id),
)
const current = computed(() => albums.value.find((a) => a.id === picked.value) ?? albums.value[0]!)

const rows = [
  ['Год издания', 'release_year'],
  ['Издание', 'edition'],
  ['Страна', 'country'],
  ['Лейбл', 'label'],
  ['Каталожный №', 'catalog_number'],
  ['Качество', 'quality'],
] as const
const theirs = (album: Album, key: (typeof rows)[number][1]) => String(album[key] ?? '')
const mine = (key: (typeof rows)[number][1]) =>
  key === 'quality' ? (c.value.quality ?? '') : chosenValue(ofField(c.value.proposals, key))

const options = computed<{ value: Decision; label: string }[]>(() => [
  { value: 'new_edition', label: 'Добавить отдельным изданием' },
  ...(auth.can('catalog.trash_album')
    ? [{ value: 'replace' as const, label: 'Заменить — старый уйдёт в корзину' }]
    : []),
  { value: 'extend', label: 'Дополнить диском' },
  { value: 'reject', label: 'Отклонить этот' },
])

function decide(decision: Decision) {
  const album = decision === 'reject' ? undefined : picked.value
  return ctx.save({ duplicate: { decision, album } })
}
const repick = () => c.value.duplicate_decision && decide(c.value.duplicate_decision)

const head = 'bg-soft px-2 py-1.5 text-[10.5px] font-extrabold text-mut'
const cell = 'border-t border-line px-2 py-1.5 font-mono [overflow-wrap:anywhere]'
</script>

<template>
  <Card
    v-if="albums.length"
    :class="['flex flex-col gap-3 p-5', ctx.invalid.duplicate && 'border-err']"
  >
    <div class="flex items-center justify-between gap-2">
      <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] text-err-ink uppercase">
        Уже есть в коллекции
      </h2>
      <span class="text-[11.5px] font-bold text-mut-ink">
        сходство {{ Math.round(current.similarity * 100) }} %
      </span>
    </div>
    <div
      class="grid text-[12px]"
      :style="{ gridTemplateColumns: `auto repeat(${albums.length + 1}, minmax(0, 1fr))` }"
    >
      <span :class="head" />
      <label v-for="a in albums" :key="a.id" :class="[head, 'flex items-start gap-1.5']">
        <input
          v-model="picked"
          type="radio"
          name="dup-album"
          class="mt-0.5 accent-brand"
          :value="a.id"
          @change="repick"
        />
        <span class="text-ink normal-case">{{ a.title }}{{ a.year ? `, ${a.year}` : '' }}</span>
      </label>
      <span :class="head">Этот</span>
      <template v-for="[label, key] in rows" :key="key">
        <span :class="[cell, 'font-body font-semibold text-mut-ink']">{{ label }}</span>
        <span v-for="a in albums" :key="a.id" :class="cell">{{ theirs(a, key) || '—' }}</span>
        <span :class="[cell, theirs(current, key) !== mine(key) && 'font-bold text-brand-ink']">
          {{ mine(key) || '—' }}
        </span>
      </template>
    </div>
    <fieldset class="flex flex-col gap-1">
      <legend class="mb-1.5 text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
        Что сделать
      </legend>
      <label
        v-for="o in options"
        :key="o.value"
        class="flex min-h-8 items-center gap-2 text-[13.5px] font-semibold"
      >
        <input
          type="radio"
          name="dup"
          class="accent-brand"
          :checked="c.duplicate_decision === o.value"
          :disabled="!ctx.editable"
          @change="decide(o.value)"
        />
        {{ o.label }}
      </label>
    </fieldset>
  </Card>
</template>
