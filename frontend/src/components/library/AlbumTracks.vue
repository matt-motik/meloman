<script setup lang="ts">
import { Flag } from 'lucide-vue-next'

import type { components } from '@/api/schema'
import Badge from '@/components/ui/Badge.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import PlayBtn from '@/components/ui/PlayBtn.vue'
import { usePlayerStore } from '@/stores/player'
import { formatDuration, plural } from '@/utils/format'

type Disc = components['schemas']['Disc']
type DiscTrack = components['schemas']['DiscTrack']

defineProps<{ discs: Disc[]; canReport: boolean }>()
defineEmits<{ play: [id: number]; report: [track: DiscTrack] }>()
const player = usePlayerStore()

const total = (discs: Disc[]) => discs.flatMap((d) => d.tracks)
</script>

<template>
  <Card class="overflow-hidden">
    <div class="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
      <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">Треки</h2>
      <span class="text-[12.5px] text-sub">
        {{ total(discs).length }} {{ plural(total(discs).length, ['трек', 'трека', 'треков']) }}
      </span>
    </div>
    <template v-for="disc in discs" :key="disc.number">
      <p
        v-if="discs.length > 1"
        class="border-t border-line bg-soft px-5 py-1.5 text-[11px] font-extrabold tracking-[0.14em] text-mut uppercase"
      >
        Диск {{ disc.number }}
      </p>
      <div
        v-for="t in disc.tracks"
        :key="t.id"
        :class="[
          'row-hl grid min-h-11 grid-cols-[34px_26px_minmax(0,1fr)_auto] items-center gap-2.5 border-t border-line px-4 py-1 first:border-t-0 md:grid-cols-[34px_30px_minmax(0,1fr)_200px_56px_34px] md:px-5',
          player.isPlaying(`album-track:${t.id}`) && 'bg-brand/[0.06]',
        ]"
      >
        <PlayBtn
          v-if="t.playable"
          :size="30"
          :playing="player.isPlaying(`album-track:${t.id}`)"
          @click="$emit('play', t.id)"
        />
        <Badge v-else :title="`Браузер не играет ${t.format.toUpperCase()}`">{{ t.format }}</Badge>
        <span class="font-mono text-[12.5px] text-mut-ink">{{ t.track_number }}</span>
        <span class="min-w-0">
          <span class="block truncate text-sm font-semibold">{{ t.title }}</span>
          <span class="block truncate text-xs text-mut-ink md:hidden">{{ t.artist_display }}</span>
        </span>
        <span class="hidden truncate text-[12.5px] text-sub md:block">{{ t.artist_display }}</span>
        <span class="text-right font-mono text-[12.5px] text-sub">{{
          formatDuration(t.duration_ms)
        }}</span>
        <Btn
          v-if="canReport"
          variant="subtle"
          size="sm"
          :icon="Flag"
          aria-label="Сообщить об ошибке в треке"
          @click="$emit('report', t)"
        />
        <span v-else />
      </div>
    </template>
  </Card>
</template>
