<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ChevronLeft, Flag, Pencil, Trash2 } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import AlbumEditModal from '@/components/library/AlbumEditModal.vue'
import AlbumJournal from '@/components/library/AlbumJournal.vue'
import AlbumTracks from '@/components/library/AlbumTracks.vue'
import ReportModal, { type ReportTarget } from '@/components/library/ReportModal.vue'
import Alert from '@/components/ui/Alert.vue'
import Badge from '@/components/ui/Badge.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import Cover from '@/components/ui/Cover.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PathMono from '@/components/ui/PathMono.vue'
import PlayBtn from '@/components/ui/PlayBtn.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useAuthStore } from '@/stores/auth'
import { usePlayerStore, type PlayerTrack } from '@/stores/player'
import { useToastsStore } from '@/stores/toasts'
import { formatDate, formatDuration, plural } from '@/utils/format'

type Schemas = components['schemas']

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const player = usePlayerStore()
const toasts = useToastsStore()
const { confirm } = useConfirm()

const id = Number(route.params.id)
const album = ref<Schemas['AlbumDetail'] | null>(null)
const journal = ref<Schemas['JournalEntry'][]>([])
const missing = ref(false)
const editing = ref(false)
const report = ref<ReportTarget | null>(null)
const syncing = ref(false)
let timer: number | undefined

async function refresh() {
  try {
    const [card, entries] = await Promise.all([
      api.get<Schemas['AlbumDetail']>(`albums/${id}`),
      api.get<Schemas['PaginatedJournalEntryList']>('journal', {
        object_type: 'catalog.album',
        object_id: id,
        page_size: 8,
      }),
    ])
    album.value = card
    journal.value = entries.results
  } catch (e) {
    stopSync()
    if (album.value) toasts.apiError(e)
    else missing.value = true
  }
}

// После правки фон переименовывает файлы и пишет теги: какое-то время перечитываем карточку
function startSync() {
  stopSync()
  syncing.value = true
  let left = 6
  timer = window.setInterval(() => {
    refresh()
    if (--left === 0) stopSync()
  }, 4000)
}
function stopSync() {
  clearInterval(timer)
  syncing.value = false
}
onMounted(refresh)
onBeforeUnmount(stopSync)

const tracks = computed(() => album.value?.discs.flatMap((d) => d.tracks) ?? [])
// Очередь — только то, что браузер умеет играть
const queue = computed<PlayerTrack[]>(() => {
  const a = album.value
  if (!a) return []
  return tracks.value
    .filter((t) => t.playable && t.audio_url)
    .map((t) => ({
      key: `album-track:${t.id}`,
      title: t.title,
      artist: t.artist_display || a.artist.name,
      album: a.title,
      coverUrl: a.thumb_url,
      audioUrl: t.audio_url,
      // Подписанная ссылка живёт два часа: свежая приходит вместе с карточкой
      reload: async () => {
        const card = await api.get<Schemas['AlbumDetail']>(`albums/${id}`)
        return card.discs.flatMap((d) => d.tracks).find((x) => x.id === t.id)?.audio_url ?? null
      },
    }))
})
const albumPlaying = computed(() => queue.value.some((t) => player.isPlaying(t.key)))

function playTrack(trackId: number) {
  const i = queue.value.findIndex((t) => t.key === `album-track:${trackId}`)
  if (i >= 0) player.toggleTrack(queue.value, i)
}
function playAlbum() {
  if (queue.value.some((t) => t.key === player.current?.key)) player.toggle()
  else player.play(queue.value, 0)
}

async function trash() {
  const a = album.value!
  const ok = await confirm({
    title: 'Убрать альбом в корзину?',
    text: `«${a.title}» пропадёт из медиатеки, а папка уйдёт в корзину. Вернуть его сможет роль «Удаление».`,
    confirmLabel: 'В корзину',
    danger: true,
  })
  if (!ok) return
  try {
    await api.post(`albums/${id}/trash`)
    toasts.ok('Альбом в корзине')
    router.push('/library')
  } catch (e) {
    toasts.apiError(e)
  }
}

const release = computed(() => {
  const a = album.value
  return [a?.release_year && `Издание ${a.release_year}`, a?.country, a?.label]
    .filter(Boolean)
    .join(' · ')
})
</script>

<template>
  <EmptyState v-if="missing" title="Альбома нет" text="Его могли убрать в корзину или удалить.">
    <Btn to="/library">В медиатеку</Btn>
  </EmptyState>

  <div v-else-if="album" class="space-y-4">
    <RouterLink
      to="/library"
      class="inline-flex items-center gap-1 text-[13px] font-bold text-deep hover:text-brand"
    >
      <ChevronLeft :size="15" />Медиатека
    </RouterLink>

    <Card class="flex flex-wrap gap-7 p-5 sm:p-[22px]">
      <div class="w-full max-w-[220px] shrink-0">
        <Cover :src="album.cover_url" :alt="album.title" zoomable />
      </div>
      <div class="flex min-w-0 flex-[1_1_320px] flex-col gap-2.5">
        <p class="text-[11px] font-extrabold tracking-[0.22em] text-brand uppercase">Альбом</p>
        <h1 class="font-display text-[34px] leading-[1.05] font-semibold uppercase sm:text-[42px]">
          {{ album.title }}
        </h1>
        <p class="text-[15px] text-sub">
          <RouterLink
            :to="{ path: '/library', query: { artist: album.artist.id } }"
            class="font-bold text-deep hover:text-brand"
          >
            {{ album.artist.name }}
          </RouterLink>
          <template v-if="album.year"> · {{ album.year }}</template>
          <template v-if="album.genre"> · {{ album.genre }}</template>
        </p>
        <div class="flex flex-wrap gap-1.5">
          <Badge tone="brand">{{ album.quality }}</Badge>
          <Badge>
            {{ tracks.length }} {{ plural(tracks.length, ['трек', 'трека', 'треков']) }} ·
            {{ formatDuration(tracks.reduce((sum, t) => sum + t.duration_ms, 0)) }}
          </Badge>
          <Badge v-if="album.edition">{{ album.edition }}</Badge>
          <Badge v-if="release">{{ release }}</Badge>
          <Badge v-if="album.catalog_number" class="font-mono">{{ album.catalog_number }}</Badge>
        </div>
        <PathMono>{{ album.path }}</PathMono>
        <div class="mt-1.5 flex flex-wrap items-center gap-2.5">
          <PlayBtn
            :size="48"
            :playing="albumPlaying"
            :disabled="!queue.length"
            @click="playAlbum"
          />
          <Btn v-if="auth.can('catalog.change_album')" :icon="Pencil" @click="editing = true"
            >Изменить</Btn
          >
          <Btn
            v-if="auth.can('reports.add_report')"
            :icon="Flag"
            @click="report = { album: id, label: album.title }"
          >
            Сообщить об ошибке
          </Btn>
          <Btn
            v-if="auth.can('catalog.trash_album')"
            variant="danger"
            :icon="Trash2"
            @click="trash"
          >
            В корзину
          </Btn>
        </div>
        <p v-if="album.added_by" class="text-[12.5px] text-mut-ink">
          Добавил {{ album.added_by.username }} · {{ formatDate(album.created_at) }}
        </p>
      </div>
    </Card>

    <Alert v-if="syncing" tone="info">
      Изменения сохранены. Папка и теги в файлах обновятся в фоне — путь сменится чуть позже, а
      результат появится в журнале ниже.
    </Alert>

    <AlbumTracks
      :discs="album.discs"
      :can-report="auth.can('reports.add_report')"
      @play="playTrack"
      @report="(t) => (report = { track: t.id, label: t.title })"
    />
    <AlbumJournal :entries="journal" />

    <AlbumEditModal v-model="editing" :album="album" @saved="(refresh(), startSync())" />
  </div>
  <ReportModal :target="report" @close="report = null" />
</template>
