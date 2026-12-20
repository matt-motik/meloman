<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Plus, Search } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import ArtistForm from '@/components/artists/ArtistForm.vue'
import ArtistRow from '@/components/artists/ArtistRow.vue'
import MergePanel from '@/components/artists/MergePanel.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Pagination from '@/components/ui/Pagination.vue'
import Seg from '@/components/ui/Seg.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { plural } from '@/utils/format'

type Artist = components['schemas']['Artist']

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const toasts = useToastsStore()
const { confirm } = useConfirm()

const data = ref<components['schemas']['PaginatedArtistList'] | null>(null)
const loading = ref(false)
const search = ref(String(route.query.q ?? ''))
const formOpen = ref(false)
const editing = ref<Artist | null>(null)
const merging = ref<Artist | null>(null)
let seq = 0
let timer: number | undefined

const sort = computed({
  get: () => (route.query.sort === 'albums' ? 'albums' : 'name'),
  set: (value) => router.push({ query: { ...route.query, sort: value, page: undefined } }),
})

const kicker = computed(() => {
  if (!data.value) return 'Словарь'
  const n = data.value.count
  return `Словарь · ${n} ${plural(n, ['исполнитель', 'исполнителя', 'исполнителей'])}`
})

watch(search, (text) => {
  window.clearTimeout(timer)
  timer = window.setTimeout(
    () => router.replace({ query: { ...route.query, q: text || undefined, page: undefined } }),
    300,
  )
})
onBeforeUnmount(() => window.clearTimeout(timer))

async function load() {
  const mine = ++seq
  loading.value = true
  try {
    const page = await api.get<components['schemas']['PaginatedArtistList']>('artists', {
      search: route.query.q as string | undefined,
      ordering: sort.value === 'albums' ? '-album_count' : 'artist_sort',
      page: route.query.page as string | undefined,
    })
    if (mine === seq) data.value = page
  } catch (error) {
    toasts.apiError(error)
  } finally {
    if (mine === seq) loading.value = false
  }
}
watch(() => route.query, load, { immediate: true })

function openForm(artist: Artist | null) {
  editing.value = artist
  formOpen.value = true
}

function mergeDone() {
  merging.value = null
  load()
}

async function remove(artist: Artist) {
  const n = artist.album_count
  const albums = `${n} ${plural(n, ['альбом', 'альбома', 'альбомов'])}`
  const agreed = await confirm({
    title: `Удалить «${artist.name}»?`,
    text: n ? `Альбомы уйдут в корзину: ${albums}.` : 'У исполнителя нет альбомов.',
    confirmLabel: 'Удалить',
    danger: true,
  })
  if (!agreed) return
  try {
    await api.delete(`artists/${artist.id}`)
    toasts.ok(`«${artist.name}» удалён`)
    if (merging.value?.id === artist.id) merging.value = null
    load()
  } catch (error) {
    toasts.apiError(error)
  }
}
</script>

<template>
  <PageHead
    :kicker="kicker"
    title="Исполнители"
    sub="Эталонные написания имён. Новый исполнитель попадает сюда, когда принимают его первый альбом, или его можно завести вручную."
  >
    <Btn
      v-if="auth.can('catalog.add_artist')"
      variant="primary"
      :icon="Plus"
      @click="openForm(null)"
    >
      Новый исполнитель
    </Btn>
  </PageHead>

  <div class="mb-5 flex flex-wrap items-center gap-3">
    <label
      class="flex h-10 max-w-md min-w-60 flex-1 items-center gap-2 rounded-full border border-line2 bg-card px-3.5"
    >
      <Search :size="16" class="text-mut" />
      <input
        v-model="search"
        type="search"
        aria-label="Поиск"
        placeholder="Имя или другое написание"
        class="min-w-0 flex-1 bg-transparent text-sm font-medium outline-none"
      />
    </label>
    <Seg
      v-model="sort"
      :options="[
        { value: 'name', label: 'По имени' },
        { value: 'albums', label: 'По числу альбомов' },
      ]"
    />
  </div>

  <div
    :class="['grid items-start gap-5', merging && 'lg:grid-cols-[minmax(0,2fr)_minmax(300px,1fr)]']"
  >
    <Card :class="['min-w-0 overflow-hidden transition-opacity', loading && 'opacity-60']">
      <div
        class="hidden h-10 grid-cols-[minmax(0,1fr)_170px_80px_116px] items-center gap-x-3.5 px-[18px] text-[10.5px] font-extrabold tracking-[0.12em] text-mut-ink uppercase md:grid"
      >
        <span>Имя</span><span>Для сортировки</span><span>Альбомов</span><span />
      </div>
      <ArtistRow
        v-for="artist in data?.results"
        :key="artist.id"
        :artist="artist"
        :active="merging?.id === artist.id"
        @edit="openForm(artist)"
        @merge="merging = artist"
        @remove="remove(artist)"
      />
      <EmptyState
        v-if="data && !data.results.length"
        title="Никого не нашли"
        text="Попробуйте другое написание имени."
      />
    </Card>
    <MergePanel
      v-if="merging"
      :key="merging.id"
      class="order-first lg:order-none"
      :source="merging"
      @done="mergeDone"
      @cancel="merging = null"
    />
  </div>

  <Pagination
    v-if="data"
    :count="data.count"
    :next="data.next ?? null"
    :previous="data.previous ?? null"
  />
  <ArtistForm v-model="formOpen" :artist="editing" @saved="load" />
</template>
