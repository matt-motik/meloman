<script setup lang="ts">
import { SkipBack, SkipForward, Volume2, VolumeX } from 'lucide-vue-next'

import { usePlayerStore } from '@/stores/player'
import { formatDuration } from '@/utils/format'
import Cover from '@/components/ui/Cover.vue'
import PlayBtn from '@/components/ui/PlayBtn.vue'

const player = usePlayerStore()

// Полоса — это сам range: пройденная часть закрашивается градиентом
function fill(value: number, max: number, color: string) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0
  return { background: `linear-gradient(to right, ${color} ${pct}%, var(--color-line2) ${pct}%)` }
}

const skip =
  'flex h-9 w-9 items-center justify-center rounded-full text-ink transition-colors hover:bg-line/60 disabled:pointer-events-none disabled:opacity-30'
const time = 'hidden w-11 font-mono text-[12px] font-medium text-sub md:block'
const value = (event: Event) => Number((event.target as HTMLInputElement).value)
</script>

<template>
  <div
    v-if="player.current"
    class="border-t border-line bg-card shadow-[0_-10px_30px_-20px_rgba(23,21,15,0.35)]"
  >
    <div
      class="mx-auto flex max-w-[1320px] flex-wrap items-center gap-x-3 px-4 pt-2 sm:px-6 md:h-[72px] md:flex-nowrap md:gap-4 md:py-0"
    >
      <div class="flex min-w-0 flex-1 items-center gap-3 md:w-[280px] md:flex-none">
        <div class="w-10 shrink-0 md:w-[46px]"><Cover :src="player.current.coverUrl" /></div>
        <div class="min-w-0">
          <p class="truncate text-sm font-bold">{{ player.current.title }}</p>
          <p class="truncate text-xs text-mut-ink">
            {{ player.current.artist }} — {{ player.current.album }}
          </p>
        </div>
      </div>

      <div class="flex shrink-0 items-center gap-1.5">
        <button type="button" :class="skip" aria-label="Предыдущий трек" @click="player.prev()">
          <SkipBack :size="18" class="fill-current" />
        </button>
        <PlayBtn :size="40" :playing="player.playing" @click="player.toggle()" />
        <button
          type="button"
          :class="skip"
          aria-label="Следующий трек"
          :disabled="!player.hasNext"
          @click="player.next()"
        >
          <SkipForward :size="18" class="fill-current" />
        </button>
      </div>

      <div
        class="order-last flex w-full items-center gap-3 pb-1.5 md:order-none md:w-auto md:flex-1 md:pb-0"
      >
        <span :class="time">{{ formatDuration(player.position * 1000) }}</span>
        <input
          type="range"
          class="min-w-0 flex-1"
          aria-label="Позиция"
          min="0"
          step="0.1"
          :max="player.duration"
          :value="player.position"
          :disabled="!player.duration"
          :style="fill(player.position, player.duration, 'var(--color-brand)')"
          @input="player.seek(value($event))"
        />
        <span :class="[time, 'text-right']">{{ formatDuration(player.duration * 1000) }}</span>
      </div>

      <div class="hidden shrink-0 items-center gap-2 md:flex">
        <component :is="player.volume > 0 ? Volume2 : VolumeX" :size="18" class="text-sub" />
        <input
          type="range"
          class="w-24"
          aria-label="Громкость"
          min="0"
          max="1"
          step="0.01"
          :value="player.volume"
          :style="fill(player.volume, 1, 'var(--color-ink)')"
          @input="player.setVolume(value($event))"
        />
      </div>
    </div>
  </div>
</template>
