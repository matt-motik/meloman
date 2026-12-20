<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Check, ChevronLeft, ChevronRight, X } from 'lucide-vue-next'

import Btn from '@/components/ui/Btn.vue'
import { coverName, coverSize, SOURCES, type Cover } from './cover'
import { useCandidateCtx } from './useCandidate'

const props = defineProps<{ covers: Cover[]; editable: boolean }>()
const index = defineModel<number | null>({ required: true })
const emit = defineEmits<{ pick: [id: number] }>()

const ctx = useCandidateCtx()
const cover = computed(() => (index.value === null ? null : (props.covers[index.value] ?? null)))

function step(delta: number) {
  if (index.value !== null) {
    index.value = (index.value + delta + props.covers.length) % props.covers.length
  }
}
function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') index.value = null
  else if (event.key === 'ArrowLeft') step(-1)
  else if (event.key === 'ArrowRight') step(1)
}
watch(cover, (now) => {
  if (now) window.addEventListener('keydown', onKey)
  else window.removeEventListener('keydown', onKey)
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

// Свайп на телефоне: короткое касание листать не должно
const startX = ref(0)
function swipe(event: TouchEvent) {
  const dx = event.changedTouches[0]!.clientX - startX.value
  if (Math.abs(dx) > 50) step(dx < 0 ? 1 : -1)
}

function pick() {
  emit('pick', cover.value!.id)
  index.value = null
}

const arrow =
  'hidden h-14 w-14 items-center justify-center rounded-full bg-white/10 hover:bg-white/20 md:flex'
</script>

<template>
  <Teleport to="body">
    <div
      v-if="cover"
      role="dialog"
      aria-modal="true"
      aria-label="Обложка крупно"
      class="fixed inset-0 z-50 flex flex-col overflow-y-auto bg-ink text-white md:bg-ink/90"
    >
      <div class="flex items-center justify-between gap-4 px-4 py-3 md:px-7 md:py-4">
        <h2 class="font-display text-[16px] tracking-[0.06em] uppercase md:text-[18px]">
          {{ ctx.artistName }} — {{ ctx.album }}
          <span
            class="block font-body text-[13px] font-semibold tracking-normal text-white/75 normal-case md:inline"
          >
            · вариант {{ (index ?? 0) + 1 }} из {{ covers.length }}
          </span>
        </h2>
        <button
          type="button"
          aria-label="Закрыть"
          class="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-white/10 hover:bg-white/20"
          @click="index = null"
        >
          <X :size="20" />
        </button>
      </div>

      <div
        class="flex flex-1 flex-wrap items-center justify-center gap-4 px-4 pb-4 md:gap-6 md:px-6"
        @touchstart.passive="startX = $event.touches[0]!.clientX"
        @touchend="swipe"
      >
        <button type="button" :class="arrow" aria-label="Предыдущий вариант" @click="step(-1)">
          <ChevronLeft :size="26" />
        </button>
        <img
          :src="cover.preview_url"
          :alt="coverName(cover)"
          class="max-h-[60dvh] max-w-full rounded-md object-contain md:max-w-[min(60vw,640px)]"
        />
        <button type="button" :class="arrow" aria-label="Следующий вариант" @click="step(1)">
          <ChevronRight :size="26" />
        </button>
        <div class="flex w-[300px] max-w-full flex-col gap-3">
          <p class="font-mono text-[15px] break-all">{{ coverName(cover) }}</p>
          <dl class="grid grid-cols-[90px_minmax(0,1fr)] gap-x-3 gap-y-2 text-[13.5px]">
            <dt class="text-white/70">Источник</dt>
            <dd class="font-semibold">{{ SOURCES[cover.source] }}</dd>
            <dt class="text-white/70">Размер</dt>
            <dd class="font-semibold">{{ coverSize(cover) || 'неизвестен' }}</dd>
            <dt class="text-white/70">Сейчас</dt>
            <dd class="font-semibold">{{ cover.is_selected ? 'выбрана' : 'не выбрана' }}</dd>
          </dl>
          <p class="text-[12.5px] leading-snug text-white/75">
            Здесь превью до 500 px. В коллекцию ляжет файл в полном размере как cover.jpg.
          </p>
          <Btn v-if="editable && !cover.is_selected" variant="primary" size="lg" @click="pick">
            Выбрать обложкой
          </Btn>
          <span class="hidden text-[12px] text-white/60 md:block"
            >← → — листать, Esc — закрыть</span
          >
        </div>
      </div>

      <nav
        aria-label="Все варианты"
        class="hscroll flex gap-2 px-4 py-3 md:justify-center md:mask-none md:px-6 md:pb-6"
      >
        <button
          v-for="(c, i) in covers"
          :key="c.id"
          type="button"
          :aria-label="coverName(c)"
          :aria-current="i === index"
          :class="[
            'relative h-11 w-11 shrink-0 rounded outline-offset-2',
            i === index ? 'outline-[3px] outline-brand' : 'outline-0',
          ]"
          @click="index = i"
        >
          <img :src="c.preview_url" alt="" class="h-full w-full rounded object-cover" />
          <span
            v-if="c.is_selected"
            class="absolute -top-1.5 -right-1.5 flex h-4 w-4 items-center justify-center rounded-full bg-ok text-white"
          >
            <Check :size="10" />
          </span>
        </button>
      </nav>
    </div>
  </Teleport>
</template>
