<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import { RouterLink } from 'vue-router'

import type { components } from '@/api/schema'
import Badge from '@/components/ui/Badge.vue'
import { formatDateTime } from '@/utils/format'
import JournalDetails from './JournalDetails.vue'
import { actionTone, targetLink } from './labels'

const props = defineProps<{ entry: components['schemas']['JournalEntry'] }>()

const open = ref(false)
const link = computed(() => {
  const target = props.entry.target
  return target ? targetLink(target.type, target.id) : null
})
const hasDetails = computed(() => {
  const details = props.entry.details
  return typeof details === 'object' && details !== null && Object.keys(details).length > 0
})

function toggle() {
  if (hasDetails.value) open.value = !open.value
}
</script>

<template>
  <div class="border-t border-line first:border-t-0">
    <div
      :class="[
        'relative grid items-center gap-x-3.5 gap-y-1 px-4 py-2.5 md:grid-cols-[140px_100px_190px_minmax(0,1fr)_28px] md:px-[18px]',
        hasDetails && 'row-hl cursor-pointer',
      ]"
      @click="toggle"
    >
      <span class="font-mono text-[12.5px] text-mut-ink">{{
        formatDateTime(entry.created_at)
      }}</span>
      <span :class="['text-[13px] font-bold', !entry.user && 'text-mut-ink']">
        {{ entry.user?.username ?? 'система' }}
      </span>
      <span class="justify-self-start">
        <Badge :tone="actionTone(entry.action)">{{ entry.action_display }}</Badge>
      </span>
      <div class="min-w-0 text-[13.5px]">
        <p class="text-sub">{{ entry.message }}</p>
        <component
          :is="link ? RouterLink : 'span'"
          v-if="entry.target"
          :to="link ?? undefined"
          :class="[
            'block truncate text-[12.5px] font-bold',
            link ? 'text-deep hover:text-brand' : 'text-mut-ink',
          ]"
          @click.stop
        >
          {{ entry.target.repr }}
        </component>
      </div>
      <button
        v-if="hasDetails"
        type="button"
        :aria-expanded="open"
        aria-label="Подробности"
        class="absolute top-3 right-4 text-mut md:static"
      >
        <ChevronRight :size="16" :class="['transition-transform', open && 'rotate-90']" />
      </button>
    </div>
    <div v-if="open" class="px-4 pb-3.5 md:ml-[172px] md:px-[18px]">
      <JournalDetails :details="entry.details" />
    </div>
  </div>
</template>
