<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search } from 'lucide-vue-next'

import { api, ApiError } from '@/api/client'
import type { components } from '@/api/schema'
import InboxRow from '@/components/inbox/InboxRow.vue'
import ScanPanel from '@/components/inbox/ScanPanel.vue'
import Card from '@/components/ui/Card.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Pagination from '@/components/ui/Pagination.vue'
import Toggle from '@/components/ui/Toggle.vue'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import { useToastsStore } from '@/stores/toasts'

type Page = components['schemas']['PaginatedCandidateList']
type Scan = components['schemas']['ScanState']

const FILTERS = [
  {
    key: 'open',
    label: 'В очереди',
    status: ['new', 'analyzing', 'ready', 'in_progress', 'adding', 'error'],
  },
  { key: 'ready', label: 'Готовы', status: ['ready'] },
  { key: 'work', label: 'В работе', status: ['in_progress', 'adding'] },
  { key: 'error', label: 'Ошибки', status: ['error'] },
  { key: 'closed', label: 'Закрытые', status: ['accepted', 'rejected'] },
]
// Пока кандидат в этих статусах, он сам скоро изменится
const BUSY = ['new', 'analyzing', 'adding']

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const inbox = useInboxStore()
const toasts = useToastsStore()

const filter = computed(() => FILTERS.find((f) => f.key === route.query.f) ?? FILTERS[0]!)
const mine = computed(() => route.query.mine === '1')
const search = ref(String(route.query.q ?? ''))
const page = ref<Page | null>(null)
const scan = ref<Scan | null>(null)
const loading = ref(true)
const starting = ref(false)

// Фильтры живут в адресе, чтобы ссылку можно было сохранить; страница сбрасывается
const set = (patch: Record<string, string | undefined>) =>
  router.replace({ query: { ...route.query, page: undefined, ...patch } })

async function load() {
  try {
    page.value = await api.get<Page>('candidates', {
      status: filter.value.status,
      taken_by: mine.value ? auth.user?.id : undefined,
      search: route.query.q as string | undefined,
      page: route.query.page as string | undefined,
      ordering: filter.value.key === 'closed' ? '-updated_at' : undefined,
    })
  } catch (error) {
    // Страницы больше нет (например, очередь уменьшилась) — вернёмся на первую
    if (error instanceof ApiError && error.status === 404 && route.query.page) set({})
    else if (!page.value) toasts.apiError(error)
  } finally {
    loading.value = false
  }
}

async function loadScan() {
  try {
    scan.value = await api.get<Scan>('scan')
  } catch {
    // Состояние сканирования не критично для списка
  }
}

async function startScan() {
  starting.value = true
  try {
    await api.post('scan')
    toasts.ok('Сканирование запущено')
    if (scan.value) scan.value = { ...scan.value, running: true }
    // Маленькая папка сканируется быстрее, чем пройдёт первый опрос: список всё равно перечитать
    wasActive = true
  } catch (error) {
    toasts.apiError(error)
  } finally {
    starting.value = false
  }
}

let wasActive = false
async function tick() {
  await loadScan()
  const active =
    !!scan.value?.running || !!page.value?.results.some((c) => BUSY.includes(c.status ?? ''))
  if (active || wasActive) {
    await load()
    void inbox.refreshReady()
  }
  wasActive = active
}

let timer = 0
let debounce = 0
onMounted(() => {
  void load()
  void loadScan()
  timer = window.setInterval(tick, 5000)
})
onBeforeUnmount(() => {
  window.clearInterval(timer)
  window.clearTimeout(debounce)
})
watch(
  () => route.query,
  () => route.name === 'inbox' && load(),
)
watch(search, (value) => {
  window.clearTimeout(debounce)
  debounce = window.setTimeout(() => set({ q: value.trim() || undefined }), 300)
})

const head = 'text-[10.5px] font-extrabold tracking-[0.12em] text-mut-ink uppercase'
</script>

<template>
  <PageHead
    kicker="Incoming"
    title="Входящие"
    sub="Папки, которые ждут проверки: возьмите альбом в работу, проверьте поля, исполнителя и обложку и подтвердите."
  >
    <ScanPanel
      :scan="scan"
      :can-scan="auth.can('intake.scan_incoming')"
      :starting="starting"
      @start="startScan"
    />
  </PageHead>

  <div class="mb-4 flex flex-wrap items-center gap-x-4 gap-y-3">
    <div
      role="tablist"
      aria-label="Фильтр по статусу"
      class="hscroll -mx-4 flex gap-1.5 px-4 md:mx-0 md:inline-flex md:flex-wrap md:gap-0.5 md:overflow-visible md:mask-none md:rounded-lg md:border md:border-line2 md:bg-card md:p-[3px] md:px-[3px]"
    >
      <button
        v-for="f in FILTERS"
        :key="f.key"
        type="button"
        role="tab"
        :aria-selected="filter.key === f.key"
        :class="[
          'h-8 shrink-0 rounded-full border px-3 text-[12.5px] font-bold transition-colors md:rounded-md md:border-0',
          filter.key === f.key
            ? 'border-ink bg-ink text-card'
            : 'border-line2 bg-card text-sub md:bg-transparent',
        ]"
        @click="set({ f: f.key === 'open' ? undefined : f.key })"
      >
        {{ f.label }}
      </button>
    </div>
    <Toggle
      v-if="auth.can('intake.take_candidate')"
      :model-value="mine"
      label="Только мои"
      @update:model-value="set({ mine: $event ? '1' : undefined })"
    />
    <label
      class="flex h-[38px] min-w-[240px] flex-1 items-center gap-2 rounded-full border border-line2 bg-card px-3.5 md:ml-auto md:max-w-[420px]"
    >
      <Search :size="16" class="shrink-0 text-mut" />
      <span class="sr-only">Поиск</span>
      <input
        v-model="search"
        type="search"
        placeholder="Исполнитель, альбом или папка"
        class="min-w-0 flex-1 bg-transparent text-[13.5px] font-medium outline-none placeholder:text-faint"
      />
    </label>
  </div>

  <Card class="overflow-hidden">
    <div
      :class="[
        head,
        'hidden h-10 items-center gap-4 border-b border-line px-[18px] md:grid md:grid-cols-[150px_minmax(0,1fr)_110px_64px_132px_210px]',
      ]"
    >
      <span>Статус</span><span>Альбом</span><span>Качество</span><span>Треков</span>
      <span>Достоверность</span><span>Замечания</span>
    </div>
    <p v-if="loading" class="px-4 py-10 text-center text-[13px] text-mut-ink">Загрузка…</p>
    <EmptyState
      v-else-if="!page?.results.length"
      title="Здесь пусто"
      text="Подходящих папок нет. Новые появятся после сканирования."
    />
    <div class="divide-y divide-line">
      <InboxRow v-for="item in page?.results" :key="item.id" :item="item" />
    </div>
  </Card>
  <Pagination
    v-if="page"
    :count="page.count"
    :next="page.next ?? null"
    :previous="page.previous ?? null"
  />
  <p class="mt-3 text-[12.5px] text-mut-ink">
    Список обновляется сам каждые 5 секунд, пока что-то сканируется, разбирается или добавляется.
  </p>
</template>
