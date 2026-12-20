<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import ReportCard from '@/components/reports/ReportCard.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Pagination from '@/components/ui/Pagination.vue'
import Seg from '@/components/ui/Seg.vue'
import { useToastsStore } from '@/stores/toasts'

const route = useRoute()
const router = useRouter()
const toasts = useToastsStore()

const data = ref<components['schemas']['PaginatedReportList'] | null>(null)
let seq = 0

// «Закрытые» — это сразу два статуса
const FILTERS: Record<string, string[]> = {
  '': [],
  created: ['created'],
  in_progress: ['in_progress'],
  closed: ['fixed', 'rejected'],
}

const status = computed({
  get: () => (String(route.query.status) in FILTERS ? String(route.query.status) : ''),
  set: (value) => router.push({ query: { status: value || undefined } }),
})

async function load() {
  const mine = ++seq
  try {
    const page = await api.get<components['schemas']['PaginatedReportList']>('reports', {
      status: FILTERS[status.value],
      page: route.query.page as string | undefined,
    })
    if (mine === seq) data.value = page
  } catch (error) {
    toasts.apiError(error)
  }
}
watch(() => route.query, load, { immediate: true })

function replace(report: components['schemas']['Report']) {
  const list = data.value?.results
  const index = list?.findIndex((item) => item.id === report.id) ?? -1
  if (list && index >= 0) list[index] = report
}
</script>

<template>
  <PageHead
    kicker="Ошибки в коллекции"
    title="Сообщения"
    sub="Любой может сообщить об ошибке в альбоме или треке — кнопкой в карточке альбома. Редактор берёт сообщение в работу, исправляет альбом и закрывает сообщение с итогом."
  />
  <Seg
    v-model="status"
    class="mb-5"
    :options="[
      { value: '', label: 'Все' },
      { value: 'created', label: 'Новые' },
      { value: 'in_progress', label: 'В работе' },
      { value: 'closed', label: 'Закрытые' },
    ]"
  />

  <div class="flex max-w-[900px] flex-col gap-3.5">
    <ReportCard
      v-for="report in data?.results"
      :key="report.id"
      :report="report"
      @updated="replace"
    />
    <EmptyState
      v-if="data && !data.results.length"
      title="Сообщений нет"
      text="Здесь появятся сообщения об ошибках в альбомах и треках."
    />
  </div>
  <Pagination
    v-if="data"
    :count="data.count"
    :next="data.next ?? null"
    :previous="data.previous ?? null"
  />
</template>
