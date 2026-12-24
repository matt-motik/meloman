<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import { api, ApiError } from '@/api/client'
import type { components } from '@/api/schema'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import Modal from '@/components/ui/Modal.vue'
import { useToastsStore } from '@/stores/toasts'

type Row = Record<string, string | number>

const props = defineProps<{ album: components['schemas']['AlbumDetail'] }>()
const emit = defineEmits<{ saved: [] }>()
const open = defineModel<boolean>({ required: true })
const toasts = useToastsStore()

const albumFields = {
  title: 'Название',
  year: 'Год',
  genre: 'Жанр',
  edition: 'Издание',
  release_year: 'Год издания',
  country: 'Страна (2 буквы)',
  label: 'Лейбл',
  catalog_number: 'Каталожный номер',
}
const trackFields = {
  disc_number: 'Диск',
  track_number: '№',
  title: 'Название',
  artist_display: 'Исполнитель',
  genre: 'Жанр',
}
const numeric = new Set(['year', 'release_year', 'artist', 'disc_number', 'track_number'])

const artists = ref<components['schemas']['Artist'][]>([])
const form = ref<{ album: Row; tracks: Record<number, Row> } | null>(null)
const errors = ref<Record<string, string[]>>({})
const saving = ref(false)
const trackIds = computed(() => props.album.discs.flatMap((d) => d.tracks.map((t) => t.id)))
const rowError = (id: number) =>
  Object.entries(errors.value)
    .filter(([key]) => key.startsWith(`t${id}.`))
    .flatMap(([, messages]) => messages)
    .join(' ')

const pick = (source: Record<string, unknown>, keys: string[]): Row =>
  Object.fromEntries(keys.map((key) => [key, (source[key] ?? '') as string | number]))

// Значения полей по карточке: нужны для сравнения, чтобы отправить только изменённое
function current() {
  const { album } = props
  const tracks = album.discs.flatMap((d) =>
    d.tracks.map((t) => [t.id, pick({ ...t, disc_number: d.number }, Object.keys(trackFields))]),
  )
  return {
    album: { ...pick(album, Object.keys(albumFields)), artist: album.artist.id },
    tracks: Object.fromEntries(tracks),
  }
}

watch(
  open,
  async (isOpen) => {
    if (!isOpen) return
    form.value = current()
    errors.value = {}
    if (artists.value.length) return
    try {
      const page = await api.get<components['schemas']['PaginatedArtistList']>('artists', {
        page_size: 200,
      })
      artists.value = page.results
    } catch (e) {
      toasts.apiError(e)
    }
  },
  { immediate: true },
)

// Пустое число уходит как null
function diff(now: Row, before: Row) {
  const body: Record<string, string | number | null> = {}
  for (const [key, value] of Object.entries(now)) {
    if (String(value) === String(before[key])) continue
    body[key] = !numeric.has(key) ? value : value === '' ? null : Number(value)
  }
  return body
}

async function save() {
  const now = form.value
  if (!now) return
  const before = current()
  saving.value = true
  errors.value = {}
  const targets: [string, Row, Row, string][] = [
    [`albums/${props.album.id}`, now.album, before.album, 'a'],
    ...trackIds.value.map((id): [string, Row, Row, string] => [
      `tracks/${id}`,
      now.tracks[id]!,
      before.tracks[id]!,
      `t${id}`,
    ]),
  ]
  let touched = false
  let failed = false
  for (const [path, row, base, prefix] of targets) {
    const body = diff(row, base)
    if (!Object.keys(body).length) continue
    try {
      await api.patch(path, body)
      touched = true
    } catch (e) {
      failed = true
      const fields = e instanceof ApiError ? e.fields : {}
      for (const [key, text] of Object.entries(fields)) errors.value[`${prefix}.${key}`] = text
      if (!Object.keys(fields).length) toasts.apiError(e)
      break
    }
  }
  saving.value = false
  // Карточку перечитывает родитель: следующее сравнение будет с сохранёнными значениями
  if (touched) emit('saved')
  if (!failed) open.value = false
}
</script>

<template>
  <Modal v-model="open" title="Изменить альбом" width="max-w-4xl">
    <form v-if="form" id="album-edit" class="space-y-5" @submit.prevent="save">
      <Alert v-if="errors['a.non_field_errors']">{{
        errors['a.non_field_errors'].join(' ')
      }}</Alert>
      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Исполнитель" :error="errors['a.artist']" class="sm:col-span-2">
          <select v-model="form.album.artist" class="input">
            <option v-for="a in artists" :key="a.id" :value="a.id">{{ a.name }}</option>
          </select>
        </Field>
        <Field
          v-for="(label, key) in albumFields"
          :key="key"
          :label="label"
          :error="errors[`a.${key}`]"
          :class="key === 'title' && 'sm:col-span-2'"
        >
          <input
            v-model="form.album[key]"
            :type="numeric.has(key) ? 'number' : 'text'"
            class="input"
          />
        </Field>
      </div>

      <h4 class="font-display text-[13px] font-semibold tracking-[0.08em] uppercase">Треки</h4>
      <div v-for="id in trackIds" :key="id" class="rounded-md border border-line p-2">
        <div class="grid grid-cols-[56px_56px_1fr] gap-2 md:grid-cols-[56px_56px_2fr_1.5fr_1fr]">
          <input
            v-for="(label, key, i) in trackFields"
            :key="key"
            v-model="form.tracks[id]![key]"
            :type="numeric.has(key) ? 'number' : 'text'"
            :min="numeric.has(key) ? 1 : undefined"
            :aria-label="label"
            :placeholder="label"
            :class="['input', i > 2 && 'col-span-3 md:col-span-1']"
          />
        </div>
        <p v-if="rowError(id)" class="mt-1.5 text-[12px] font-bold text-err-ink" role="alert">
          {{ rowError(id) }}
        </p>
      </div>
    </form>
    <template #footer>
      <Btn @click="open = false">Отмена</Btn>
      <Btn variant="primary" type="submit" form="album-edit" :loading="saving">Сохранить</Btn>
    </template>
  </Modal>
</template>
