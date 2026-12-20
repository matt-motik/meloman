<script setup lang="ts">
import type { components } from '@/api/schema'
import Badge, { type Tone } from '@/components/ui/Badge.vue'
import Card from '@/components/ui/Card.vue'
import { formatDateTime } from '@/utils/format'

defineProps<{ entries: components['schemas']['JournalEntry'][] }>()

const tones: Record<string, Tone> = {
  error: 'err',
  files_move: 'info',
  tags_write: 'info',
  create: 'ok',
  restore: 'ok',
}
</script>

<template>
  <Card class="p-5">
    <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
      Журнал альбома
    </h2>
    <p class="mt-1 mb-3 text-[12.5px] text-mut-ink">
      После правки файлы переименовываются в фоне, поэтому путь обновится чуть позже.
    </p>
    <p v-if="!entries.length" class="text-[13px] text-mut-ink">Записей пока нет.</p>
    <ul class="space-y-2">
      <li
        v-for="e in entries"
        :key="e.id"
        class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]"
      >
        <span class="font-mono text-[12px] text-mut-ink">{{ formatDateTime(e.created_at) }}</span>
        <span class="font-bold">{{ e.user?.username ?? 'система' }}</span>
        <Badge :tone="tones[e.action] ?? 'mut'">{{ e.action_display }}</Badge>
        <span class="min-w-0 text-sub">{{ e.message }}</span>
      </li>
    </ul>
  </Card>
</template>
