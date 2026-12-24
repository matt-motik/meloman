<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { ChevronLeft, Trash2 } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import Cover from '@/components/ui/Cover.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import Modal from '@/components/ui/Modal.vue'
import PageHead from '@/components/ui/PageHead.vue'
import PathMono from '@/components/ui/PathMono.vue'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { formatDateTime, formatSize, plural } from '@/utils/format'

type Schemas = components['schemas']

const auth = useAuthStore()
const toasts = useToastsStore()

const data = ref<Schemas['TrashContents'] | null>(null)
const restoring = ref<number | null>(null)
const purging = ref(false)
const busy = ref(false)

async function load() {
  try {
    data.value = await api.get<Schemas['TrashContents']>('trash')
  } catch (e) {
    toasts.apiError(e)
  }
}
onMounted(load)

const empty = computed(() => !data.value?.albums.length && !data.value?.rejected.length)
const summary = computed(() => {
  const { albums = [], rejected = [] } = data.value ?? {}
  const bytes = [...albums, ...rejected].reduce((sum, item) => sum + item.size, 0)
  return `${albums.length} ${plural(albums.length, ['альбом', 'альбома', 'альбомов'])} · ${formatSize(bytes)}`
})
const who = (verb: string, by: Schemas['TrashUser'] | null, at: string | null) =>
  [by && `${verb} ${by.username}`, at && formatDateTime(at)].filter(Boolean).join(' · ')

async function restore(album: Schemas['TrashedAlbum']) {
  restoring.value = album.id
  try {
    await api.post(`albums/${album.id}/restore`)
    toasts.ok(`«${album.title}» вернулся в медиатеку`)
    await load()
  } catch (e) {
    // Причину (папка занята, такой альбом уже есть) бэкенд пишет в detail
    toasts.apiError(e)
  } finally {
    restoring.value = null
  }
}

// Удаляется только то, что показано в окне: передаются id из списка, а не «всё, что есть»
async function purge() {
  if (!data.value) return
  busy.value = true
  try {
    const done = await api.post<Schemas['TrashPurgeResult']>('trash/purge', {
      albums: data.value.albums.map((a) => a.id),
      rejected: data.value.rejected.map((r) => r.id),
    })
    toasts.ok(
      `Удалено: ${done.albums} ${plural(done.albums, ['альбом', 'альбома', 'альбомов'])}, отклонённых папок — ${done.rejected}`,
    )
    purging.value = false
    await load()
  } catch (e) {
    toasts.apiError(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <RouterLink
    to="/library"
    class="mb-4 inline-flex items-center gap-1 text-[13px] font-bold text-deep hover:text-brand"
  >
    <ChevronLeft :size="15" />Медиатека
  </RouterLink>
  <PageHead
    :kicker="data ? summary : 'Медиатека'"
    title="Корзина"
    sub="Альбомы из корзины не видны в медиатеке. Вернуть их может роль «Удаление», удалить с диска насовсем — только владелец."
  >
    <Btn
      v-if="auth.can('catalog.purge_trash') && !empty"
      variant="danger"
      :icon="Trash2"
      @click="purging = true"
    >
      Очистить корзину
    </Btn>
  </PageHead>

  <EmptyState
    v-if="data && empty"
    title="Корзина пуста"
    text="Убранные альбомы и отклонённые папки появятся здесь."
  />
  <div v-if="data?.albums.length" class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
    <Card v-for="a in data.albums" :key="a.id" class="flex gap-3.5 p-4">
      <div class="w-16 shrink-0 self-start opacity-75"><Cover /></div>
      <div class="flex min-w-0 flex-1 flex-col gap-1">
        <p class="text-[14.5px] font-bold">{{ a.artist }} — {{ a.title }}</p>
        <p class="text-[12.5px] text-sub">
          {{ [a.year, a.edition, a.quality].filter(Boolean).join(' · ') }}
        </p>
        <p class="text-[12px] text-mut-ink">
          {{ who('убрал', a.deleted_by, a.deleted_at) }} · {{ formatSize(a.size) }}
        </p>
        <Btn
          v-if="auth.can('catalog.restore_album')"
          variant="primary"
          size="sm"
          class="mt-1.5 self-start"
          :loading="restoring === a.id"
          @click="restore(a)"
        >
          Восстановить
        </Btn>
      </div>
    </Card>
  </div>

  <template v-if="data?.rejected.length">
    <h2 class="mt-8 mb-3 font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
      Отклонённые папки
    </h2>
    <Card class="divide-y divide-line">
      <div
        v-for="r in data.rejected"
        :key="r.id"
        class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3"
      >
        <PathMono>{{ r.path || 'Incoming' }}</PathMono>
        <span class="text-[12px] text-mut-ink">
          {{ who('отклонил', r.finished_by, r.finished_at) }} · {{ formatSize(r.size) }}
        </span>
      </div>
    </Card>
  </template>

  <Modal v-model="purging" title="Очистить корзину?" width="max-w-lg">
    <p class="mb-3 text-sm leading-relaxed text-sub">
      Файлы удалятся с диска насовсем, вернуть их будет нельзя. Будет удалено:
    </p>
    <ul class="divide-y divide-line rounded-md border border-line text-[13px]">
      <li v-for="a in data?.albums" :key="`a${a.id}`" class="flex justify-between gap-3 px-3 py-2">
        <span class="font-bold">{{ a.artist }} — {{ a.title }}</span>
        <span class="shrink-0 font-mono text-mut-ink">{{ formatSize(a.size) }}</span>
      </li>
      <li
        v-for="r in data?.rejected"
        :key="`r${r.id}`"
        class="flex justify-between gap-3 px-3 py-2"
      >
        <PathMono>{{ r.path || 'Incoming' }}</PathMono>
        <span class="shrink-0 font-mono text-mut-ink">{{ formatSize(r.size) }}</span>
      </li>
    </ul>
    <template #footer>
      <Btn @click="purging = false">Отмена</Btn>
      <Btn variant="danger" :loading="busy" @click="purge">Удалить навсегда</Btn>
    </template>
  </Modal>
</template>
