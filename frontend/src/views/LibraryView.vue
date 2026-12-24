<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { Trash2 } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import LibraryFilters from '@/components/library/LibraryFilters.vue'
import Btn from '@/components/ui/Btn.vue'
import Cover from '@/components/ui/Cover.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Pagination from '@/components/ui/Pagination.vue'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { plural } from '@/utils/format'

type Schemas = components['schemas']

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const toasts = useToastsStore()

const albums = ref<Schemas['PaginatedAlbumList'] | null>(null)
const artists = ref<Schemas['Artist'][]>([])
const genres = ref<string[]>([])
const trashed = ref(0)
const loading = ref(false)

const filterKeys = ['search', 'artist', 'genre', 'year', 'audio_format', 'ordering']
const query = computed(() =>
  Object.fromEntries(
    filterKeys.filter((k) => route.query[k]).map((k) => [k, String(route.query[k])]),
  ),
)
const filtered = computed(() => Object.keys(query.value).some((k) => k !== 'ordering'))

// Ответ не на последний запрос отбрасывается: фильтры меняются быстрее, чем отвечает сервер
let last = 0
async function load() {
  if (route.name !== 'library') return
  const mine = ++last
  loading.value = true
  try {
    const page = await api.get<Schemas['PaginatedAlbumList']>('albums', {
      ...query.value,
      page: String(route.query.page ?? ''),
    })
    if (mine === last) albums.value = page
  } catch (e) {
    toasts.apiError(e)
  } finally {
    if (mine === last) loading.value = false
  }
}
watch(() => route.fullPath, load, { immediate: true })

function change(patch: Record<string, string>) {
  const clean = Object.fromEntries(Object.entries(patch).map(([k, v]) => [k, v || undefined]))
  router.replace({ query: { ...route.query, ...clean, page: undefined } })
}

onMounted(async () => {
  try {
    const [g, a, t] = await Promise.all([
      api.get<string[]>('genres'),
      api.get<Schemas['PaginatedArtistList']>('artists', { page_size: 200 }),
      api.get<Schemas['TrashContents']>('trash'),
    ])
    genres.value = g
    artists.value = a.results
    trashed.value = t.albums.length + t.rejected.length
  } catch (e) {
    toasts.apiError(e)
  }
})
</script>

<template>
  <PageHead kicker="Коллекция" title="Медиатека">
    <Btn v-if="auth.can('catalog.view_album')" to="/trash" :icon="Trash2" size="sm">
      Корзина<template v-if="trashed"> · {{ trashed }}</template>
    </Btn>
  </PageHead>

  <LibraryFilters :query="query" :artists="artists" :genres="genres" @change="change" />

  <template v-if="albums">
    <p class="mt-4 mb-3 text-[12.5px] text-sub">
      Найдено {{ albums.count }} {{ plural(albums.count, ['альбом', 'альбома', 'альбомов']) }}
    </p>
    <EmptyState
      v-if="!albums.results.length"
      :title="filtered ? 'Ничего не нашлось' : 'Медиатека пуста'"
      :text="
        filtered
          ? 'Попробуйте другие слова или уберите фильтры.'
          : 'Альбомы появятся после приёмки во «Входящих».'
      "
    >
      <Btn v-if="filtered" @click="router.replace({ query: {} })">Сбросить фильтры</Btn>
    </EmptyState>
    <div
      v-else
      :class="[
        'grid grid-cols-2 gap-3 transition-opacity sm:grid-cols-3 sm:gap-4 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6',
        loading && 'opacity-60',
      ]"
    >
      <RouterLink
        v-for="a in albums.results"
        :key="a.id"
        :to="`/albums/${a.id}`"
        class="card-hover block min-w-0 rounded-lg border border-line bg-card p-2.5 shadow-[0_1px_2px_rgba(23,21,15,0.05)]"
      >
        <Cover :src="a.thumb_url" :alt="a.title" />
        <p class="mt-2.5 truncate text-sm font-bold" :title="a.title">{{ a.title }}</p>
        <p class="truncate text-[12.5px] text-sub">
          {{ a.artist.name }}<template v-if="a.year"> · {{ a.year }}</template>
        </p>
        <p class="mt-0.5 truncate font-mono text-[11.5px] text-brand-ink">{{ a.quality }}</p>
      </RouterLink>
    </div>
    <Pagination
      :count="albums.count"
      :next="albums.next ?? null"
      :previous="albums.previous ?? null"
    />
  </template>
</template>
