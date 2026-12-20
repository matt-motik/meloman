<script setup lang="ts">
import { computed } from 'vue'

import type { components } from '@/api/schema'
import Badge, { type Tone } from './Badge.vue'

type CandidateStatus = components['schemas']['CandidateStatusEnum']
type ReportStatus = components['schemas']['ReportStatusEnum']

const props = withDefaults(
  defineProps<{ status: CandidateStatus | ReportStatus; kind?: 'candidate' | 'report' }>(),
  { kind: 'candidate' },
)

// Подписи — как в API, чтобы бейдж и текст ответа не расходились
const candidate: Record<CandidateStatus, [Tone, string]> = {
  new: ['mut', 'Новый'],
  analyzing: ['brand', 'Анализ'],
  ready: ['ok', 'Готов к проверке'],
  in_progress: ['info', 'В работе'],
  adding: ['brand', 'Добавляется'],
  accepted: ['ok', 'Принят'],
  rejected: ['mut', 'Отклонён'],
  error: ['err', 'Ошибка разбора'],
}
const report: Record<ReportStatus, [Tone, string]> = {
  created: ['info', 'Создано'],
  in_progress: ['brand', 'В работе'],
  fixed: ['ok', 'Исправлено'],
  rejected: ['mut', 'Отклонено'],
}

const view = computed<[Tone, string]>(() => {
  const map: Record<string, [Tone, string]> = props.kind === 'report' ? report : candidate
  return map[props.status] ?? ['mut', props.status]
})
// Точка мигает, пока кандидат что-то делает сам: разбирается или добавляется
const busy = computed(
  () => props.kind === 'candidate' && ['analyzing', 'adding'].includes(props.status),
)
</script>

<template>
  <Badge :tone="view[0]" :dot="busy">{{ view[1] }}</Badge>
</template>
