<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import Field from '@/components/ui/Field.vue'
import { useFieldErrors } from '@/composables/useFieldErrors'
import { useToastsStore } from '@/stores/toasts'
import { plural } from '@/utils/format'

type Artist = components['schemas']['Artist']

const props = defineProps<{ source: Artist }>()
const emit = defineEmits<{ done: []; cancel: [] }>()

const toasts = useToastsStore()
const { errors, clear, fail } = useFieldErrors()
const query = ref('')
const target = ref<Artist | null>(null)
const found = ref<Artist[]>([])
const busy = ref(false)
let timer: number | undefined

const label = (a: Artist) => (a.disambiguation ? `${a.name} (${a.disambiguation})` : a.name)

watch(query, (text) => {
  if (target.value && text === label(target.value)) return
  target.value = null
  window.clearTimeout(timer)
  timer = window.setTimeout(() => search(text), 250)
})
onBeforeUnmount(() => window.clearTimeout(timer))

async function search(text: string) {
  if (!text.trim()) {
    found.value = []
    return
  }
  try {
    const page = await api.get<components['schemas']['PaginatedArtistList']>('artists', {
      search: text,
      page_size: 6,
    })
    found.value = page.results.filter((a) => a.id !== props.source.id)
  } catch (error) {
    toasts.apiError(error)
  }
}

function pick(artist: Artist) {
  target.value = artist
  query.value = label(artist)
  found.value = []
}

const warning = computed(() => {
  const n = props.source.album_count
  const albums = `${n} ${plural(n, ['альбом перейдёт', 'альбома перейдут', 'альбомов перейдут'])}`
  const files = plural(n, ['его', 'их', 'их'])
  const to = target.value ? label(target.value) : 'выбранному исполнителю'
  return `${albums} к ${to}, теги перепишутся во всех ${files} файлах, папки переименуются по шаблону.`
})

async function merge() {
  if (!target.value) return
  busy.value = true
  clear()
  try {
    await api.post(`artists/${props.source.id}/merge`, { into: target.value.id })
    toasts.ok(`«${props.source.name}» слит с «${target.value.name}»`)
    emit('done')
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Card class="flex flex-col gap-3.5 p-[18px]">
    <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
      Слить исполнителей
    </h2>
    <div>
      <span class="mb-1.5 block text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
        Кого
      </span>
      <div class="rounded-md border border-line bg-soft px-3 py-2.5 text-sm">
        <b>{{ label(source) }}</b>
        <span class="text-mut-ink">
          · {{ source.album_count }}
          {{ plural(source.album_count, ['альбом', 'альбома', 'альбомов']) }}
        </span>
      </div>
    </div>
    <div class="relative">
      <Field label="С кем — останется это имя" :error="errors.into">
        <input v-model="query" class="input" placeholder="Начните вводить имя" />
      </Field>
      <ul
        v-if="found.length"
        class="absolute z-10 mt-1 w-full overflow-hidden rounded-md border border-line2 bg-card shadow-lg"
      >
        <li v-for="artist in found" :key="artist.id">
          <button
            type="button"
            class="row-hl flex w-full justify-between gap-3 px-3 py-2 text-left text-sm"
            @click="pick(artist)"
          >
            <span class="truncate font-semibold">{{ label(artist) }}</span>
            <span class="shrink-0 font-mono text-[12px] text-mut-ink">{{
              artist.album_count
            }}</span>
          </button>
        </li>
      </ul>
    </div>
    <Alert v-if="errors.non_field_errors">
      <p v-for="text in errors.non_field_errors" :key="text">{{ text }}</p>
    </Alert>
    <div
      class="rounded-md border border-brand/30 bg-brand/[0.07] px-3 py-2.5 text-[12.5px] leading-relaxed text-sub"
    >
      <b class="mr-1 text-brand-ink">!</b>{{ warning }}
    </div>
    <div class="flex gap-2.5">
      <Btn variant="primary" class="flex-1" :disabled="!target" :loading="busy" @click="merge">
        Слить
      </Btn>
      <Btn class="flex-1" @click="emit('cancel')">Отмена</Btn>
    </div>
  </Card>
</template>
