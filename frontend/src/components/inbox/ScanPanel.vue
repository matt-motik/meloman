<script setup lang="ts">
import { computed } from 'vue'
import { RefreshCw } from 'lucide-vue-next'

import type { components } from '@/api/schema'
import Btn from '@/components/ui/Btn.vue'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  scan: components['schemas']['ScanState'] | null
  canScan: boolean
  starting: boolean
}>()
defineEmits<{ start: [] }>()

const last = computed(() => {
  const s = props.scan
  if (!s) return ''
  if (s.running) return 'Идёт сканирование…'
  const at = s.finished_at ?? s.started_at
  if (!at) return 'Сканирований ещё не было'
  if (s.completed === false) return 'Папка Incoming не найдена — проверьте, что диск подключён'
  const found = s.summary
    ? `: новых ${s.summary.new}, изменилось ${s.summary.changed}${s.summary.vanished ? `, пропало ${s.summary.vanished}` : ''}`
    : ''
  return `Сканирование ${formatDateTime(at)}${found}`
})
</script>

<template>
  <div
    v-if="scan"
    class="flex items-center gap-4 rounded-lg border border-line bg-card py-3 pr-3.5 pl-4 shadow-[0_1px_2px_rgba(23,21,15,0.05)]"
  >
    <div class="text-[12.5px] leading-relaxed text-sub">
      <p class="font-semibold text-ink">{{ last }}</p>
      <p v-if="scan.next_run_at && !scan.running">
        Следующее — {{ formatDateTime(scan.next_run_at) }}
      </p>
    </div>
    <Btn
      v-if="canScan"
      variant="primary"
      :icon="RefreshCw"
      :loading="scan.running || starting"
      @click="$emit('start')"
    >
      Сканировать
    </Btn>
  </div>
</template>
