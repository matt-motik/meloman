<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import ConfidenceBar from '@/components/inbox/ConfidenceBar.vue'
import CandidateActions from '@/components/candidate/CandidateActions.vue'
import CandidateAnalysis from '@/components/candidate/CandidateAnalysis.vue'
import CandidateFields from '@/components/candidate/CandidateFields.vue'
import CandidateTarget from '@/components/candidate/CandidateTarget.vue'
import { provideCandidate } from '@/components/candidate/useCandidate'
import Alert from '@/components/ui/Alert.vue'
import Badge from '@/components/ui/Badge.vue'
import PathMono from '@/components/ui/PathMono.vue'
import StatusBadge from '@/components/ui/StatusBadge.vue'
import { useInboxStore } from '@/stores/inbox'
import { useToastsStore } from '@/stores/toasts'
import { formatDuration, plural } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const inbox = useInboxStore()
const ctx = provideCandidate(Number(route.params.id))
const tab = ref<'fields' | 'analysis' | 'target'>('fields')

const parsing = computed(() => ['new', 'analyzing'].includes(ctx.card.status ?? ''))
const failedAdding = computed(() => ctx.card.parse_errors.find((i) => i.code === 'adding_failed'))
const title = computed(
  () =>
    [ctx.artistName, ctx.album].filter(Boolean).join(' — ') ||
    ctx.card.path?.split('/').pop() ||
    'Incoming (корень)',
)
const cue = computed(() => ctx.card.tracks.some((t) => t.cue_start_ms != null))
const duration = computed(() => ctx.card.tracks.reduce((sum, t) => sum + t.duration_ms, 0))
const tabs = computed(() => [
  { key: 'fields' as const, label: 'Поля' },
  {
    key: 'analysis' as const,
    label: `Разбор${ctx.card.parse_errors.length ? ` · ${ctx.card.parse_errors.length}` : ''}`,
  },
  { key: 'target' as const, label: 'В коллекцию' },
])
const hasBar = computed(() => ctx.can.take || ctx.can.accept || ctx.can.reject)

// Пока кандидат разбирается или добавляется, карточка обновляется сама
let timer = 0
let waits = 0
function tick() {
  const { status, trash_path: trash } = ctx.card
  // Папка отклонённого переносится в фоне, время ожидания её адреса ограничено
  const moving = status === 'rejected' && !trash && ++waits <= 5
  if (['new', 'analyzing', 'adding'].includes(status ?? '') || moving) ctx.load().catch(() => {})
}
onMounted(async () => {
  try {
    await ctx.load()
  } catch (error) {
    useToastsStore().apiError(error)
    router.replace('/inbox')
    return
  }
  timer = window.setInterval(tick, 3000)
})
onBeforeUnmount(() => window.clearInterval(timer))
watch(
  () => ctx.card?.status,
  (status) => {
    if (status) void inbox.refreshReady()
  },
  { immediate: true },
)

// Колонки: на планшете «Поля» слева во всю высоту, «Разбор» и «В коллекцию» справа
const show = (key: typeof tab.value) => (tab.value === key ? '' : 'max-md:hidden')
</script>

<template>
  <template v-if="ctx.loaded">
    <RouterLink to="/inbox" class="text-[13px] font-bold text-brand-ink hover:text-brand">
      ← Входящие
    </RouterLink>

    <section class="mt-3 mb-5 flex flex-wrap items-end justify-between gap-4">
      <div class="min-w-0 flex-[1_1_480px]">
        <div class="mb-2 flex flex-wrap gap-1.5">
          <StatusBadge :status="ctx.card.status!" />
          <Badge v-if="ctx.card.taken_by" tone="info">{{ ctx.card.taken_by.username }}</Badge>
          <Badge v-if="cue">
            Образ CUE → {{ ctx.card.tracks.length }}
            {{ plural(ctx.card.tracks.length, ['трек', 'трека', 'треков']) }}
          </Badge>
          <Badge v-if="ctx.card.quality">{{ ctx.card.quality }}</Badge>
          <Badge v-if="duration">{{ formatDuration(duration) }}</Badge>
        </div>
        <h1
          class="font-display text-[26px] leading-[1.1] font-semibold tracking-tight uppercase md:text-[34px]"
        >
          {{ title }}
        </h1>
        <PathMono class="mt-1.5 block">{{ ctx.card.path || 'Incoming' }}</PathMono>
      </div>
      <div class="w-[150px]">
        <p class="mb-1.5 text-[10.5px] font-extrabold tracking-[0.12em] text-mut-ink uppercase">
          Достоверность
        </p>
        <ConfidenceBar :value="ctx.card.confidence" />
      </div>
    </section>

    <Alert v-if="failedAdding" class="mb-4">
      Добавить альбом не вышло: {{ failedAdding.message }}
    </Alert>
    <Alert v-if="parsing" tone="info">Кандидат разбирается — карточка обновится сама.</Alert>

    <template v-else>
      <div
        role="tablist"
        aria-label="Части проверки"
        class="mb-4 grid grid-cols-3 gap-0.5 rounded-lg border border-line2 bg-card p-[3px] md:hidden"
      >
        <button
          v-for="t in tabs"
          :key="t.key"
          type="button"
          role="tab"
          :aria-selected="tab === t.key"
          :class="[
            'h-9 rounded-md text-[12.5px] font-bold',
            tab === t.key ? 'bg-ink text-card' : 'text-sub',
          ]"
          @click="tab = t.key"
        >
          {{ t.label }}
        </button>
      </div>

      <div
        class="grid grid-cols-1 items-start gap-4 md:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)_minmax(0,1fr)]"
      >
        <div :class="[show('analysis'), 'md:col-start-2 md:row-start-1 xl:col-start-1']">
          <CandidateAnalysis />
        </div>
        <div
          :class="[
            show('fields'),
            'md:col-start-1 md:row-span-2 md:row-start-1 xl:col-start-2 xl:row-span-1',
          ]"
        >
          <CandidateFields />
        </div>
        <div
          :class="[show('target'), 'md:col-start-2 md:row-start-2 xl:col-start-3 xl:row-start-1']"
        >
          <CandidateTarget />
        </div>
      </div>

      <!-- Телефон: «Отклонить» и «Подтвердить» закреплены внизу вместо вкладок -->
      <Teleport v-if="hasBar" defer to="#bottom-actions">
        <div
          class="border-t border-line bg-card p-3 shadow-[0_-10px_30px_-20px_rgba(23,21,15,0.35)] md:hidden"
        >
          <CandidateActions bar />
        </div>
      </Teleport>
    </template>
  </template>
</template>
