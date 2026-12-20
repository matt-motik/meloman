<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'

import type { components } from '@/api/schema'
import PathMono from '@/components/ui/PathMono.vue'
import StatusBadge from '@/components/ui/StatusBadge.vue'
import { plural, timeAgo } from '@/utils/format'
import ConfidenceBar from './ConfidenceBar.vue'

const props = defineProps<{ item: components['schemas']['Candidate'] }>()

const title = computed(
  () =>
    [props.item.detected_artist, props.item.detected_album].filter(Boolean).join(' — ') ||
    props.item.path?.split('/').pop() ||
    'Incoming (корень)',
)

const WAITING = { new: 'Ждёт разбора', analyzing: 'Идёт разбор', adding: 'Перенос в коллекцию' }

// Что главное в замечаниях: ошибки, потом предупреждения
const note = computed(() => {
  const { status, error_count: errors, warning_count: warnings, updated_at } = props.item
  if (errors) return [`${errors} ${plural(errors, ['ошибка', 'ошибки', 'ошибок'])}`, 'text-err-ink']
  if (warnings) {
    return [
      `${warnings} ${plural(warnings, ['предупреждение', 'предупреждения', 'предупреждений'])}`,
      'text-brand-ink',
    ]
  }
  if (status && status in WAITING) return [WAITING[status as keyof typeof WAITING], 'text-mut-ink']
  if (status === 'accepted' || status === 'rejected') return [timeAgo(updated_at), 'text-mut-ink']
  return ['Без замечаний', 'text-ok-ink']
})

const who = computed(() => {
  const { taken_by: user, taken_at: at, status } = props.item
  if (!user) return status === 'ready' ? 'Свободен' : ''
  const verb = status === 'adding' ? 'Подтвердил' : 'Взял'
  return `${verb} ${user.username}${at && status === 'in_progress' ? `, ${timeAgo(at)}` : ''}`
})

const phoneLine = computed(() =>
  [
    props.item.quality,
    props.item.track_count
      ? `${props.item.track_count} ${plural(props.item.track_count, ['трек', 'трека', 'треков'])}`
      : '',
    note.value[0],
    props.item.duplicate_album_id ? 'есть в коллекции' : '',
  ]
    .filter(Boolean)
    .join(' · '),
)
</script>

<template>
  <RouterLink
    :to="`/inbox/${item.id}`"
    class="row-hl grid items-center gap-x-4 gap-y-1 px-4 py-3 max-md:grid-cols-[1fr_auto] md:min-h-[72px] md:grid-cols-[150px_minmax(0,1fr)_110px_64px_132px_210px] md:px-[18px]"
  >
    <span class="justify-self-start max-md:order-1"><StatusBadge :status="item.status!" /></span>
    <span class="flex min-w-0 flex-col gap-0.5 max-md:order-3 max-md:col-span-2">
      <span class="truncate text-[14.5px] font-bold">{{ title }}</span>
      <PathMono class="truncate">{{ item.path || 'Incoming' }}</PathMono>
    </span>
    <span class="font-mono text-[12.5px] text-sub max-md:hidden">{{ item.quality || '—' }}</span>
    <span class="font-mono text-[12.5px] text-sub max-md:hidden">{{
      item.track_count || '—'
    }}</span>
    <ConfidenceBar :value="item.confidence" class="max-md:order-2 max-md:justify-self-end" />
    <span class="flex min-w-0 flex-col gap-0.5 text-[12.5px] max-md:hidden">
      <span :class="['truncate font-semibold', note[1]]">{{ note[0] }}</span>
      <span v-if="item.duplicate_album_id" class="truncate font-semibold text-err-ink">
        Уже есть в коллекции
      </span>
      <span class="truncate text-mut-ink">{{ who }}</span>
    </span>
    <span class="truncate text-[12px] text-mut-ink max-md:order-4 max-md:col-span-2 md:hidden">
      {{ phoneLine }}
    </span>
  </RouterLink>
</template>
