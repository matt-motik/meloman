<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import JournalRow from '@/components/journal/JournalRow.vue'
import { ACTIONS } from '@/components/journal/labels'
import Card from '@/components/ui/Card.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import Field from '@/components/ui/Field.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Pagination from '@/components/ui/Pagination.vue'
import { useToastsStore } from '@/stores/toasts'

const route = useRoute()
const router = useRouter()
const toasts = useToastsStore()

const data = ref<components['schemas']['PaginatedJournalEntryList'] | null>(null)
const loading = ref(false)
const search = ref(String(route.query.q ?? ''))
let seq = 0
let timer: number | undefined

function text(key: string): string {
  const value = route.query[key]
  return typeof value === 'string' ? value : ''
}

function setFilter(key: string, value: string) {
  router.push({ query: { ...route.query, [key]: value || undefined, page: undefined } })
}

watch(search, (value) => {
  window.clearTimeout(timer)
  timer = window.setTimeout(
    () => router.replace({ query: { ...route.query, q: value || undefined, page: undefined } }),
    300,
  )
})
onBeforeUnmount(() => window.clearTimeout(timer))

// «По» включает выбранный день, а сервер берёт записи строго до границы
function dayAfter(day: string): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + 1)
  return date.toISOString().slice(0, 10)
}

async function load() {
  const mine = ++seq
  loading.value = true
  try {
    const from = text('from')
    const to = text('to')
    const page = await api.get<components['schemas']['PaginatedJournalEntryList']>('journal', {
      action: text('action'),
      date_from: from && `${from}T00:00:00`,
      date_to: to && `${dayAfter(to)}T00:00:00`,
      search: text('q'),
      page: text('page'),
    })
    if (mine === seq) data.value = page
  } catch (error) {
    toasts.apiError(error)
  } finally {
    if (mine === seq) loading.value = false
  }
}
watch(() => route.query, load, { immediate: true })
</script>

<template>
  <PageHead
    kicker="Кто, что и когда"
    title="Журнал"
    sub="Все действия людей и фоновых задач: сканирование, приёмка, теги, перенос файлов, корзина, ошибки."
  />

  <Card class="mb-5 grid gap-3 p-3.5 sm:grid-cols-2 lg:grid-cols-[1.3fr_1fr_1fr_2fr]">
    <Field label="Действие">
      <select
        class="input"
        :value="text('action')"
        @change="setFilter('action', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">Все действия</option>
        <option v-for="(name, code) in ACTIONS" :key="code" :value="code">{{ name }}</option>
      </select>
    </Field>
    <Field label="С">
      <input
        type="date"
        class="input"
        :value="text('from')"
        @change="setFilter('from', ($event.target as HTMLInputElement).value)"
      />
    </Field>
    <Field label="По">
      <input
        type="date"
        class="input"
        :value="text('to')"
        @change="setFilter('to', ($event.target as HTMLInputElement).value)"
      />
    </Field>
    <Field label="Поиск">
      <input v-model="search" type="search" class="input" placeholder="Текст, альбом или логин" />
    </Field>
  </Card>

  <Card :class="['overflow-hidden transition-opacity', loading && 'opacity-60']">
    <JournalRow v-for="entry in data?.results" :key="entry.id" :entry="entry" />
    <EmptyState
      v-if="data && !data.results.length"
      title="Записей нет"
      text="По этим условиям в журнале пусто."
    />
  </Card>
  <Pagination
    v-if="data"
    :count="data.count"
    :next="data.next ?? null"
    :previous="data.previous ?? null"
  />
</template>
