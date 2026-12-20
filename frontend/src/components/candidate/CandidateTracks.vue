<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown } from 'lucide-vue-next'

import Badge from '@/components/ui/Badge.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import PlayBtn from '@/components/ui/PlayBtn.vue'
import { usePlayerStore } from '@/stores/player'
import FieldChips from './FieldChips.vue'
import { chosenValue, ofField, useCandidateCtx } from './useCandidate'

const ctx = useCandidateCtx()
const player = usePlayerStore()
const open = ref<number | null>(null)

const tracks = computed(() => ctx.card.tracks)
const multiDisc = computed(() => tracks.value.some((t) => (t.disc_number ?? 1) > 1))

const value = (t: (typeof tracks.value)[number], field: 'track_title' | 'track_artist') =>
  chosenValue(ofField(t.proposals, field))
const number = (t: (typeof tracks.value)[number]) => {
  const n = t.track_number ? String(t.track_number).padStart(2, '0') : '??'
  return multiDisc.value ? `${t.disc_number}-${n}` : n
}

// Один запрос на все треки: у кого исполнитель уже тот же, не трогаем
function artistToTracks() {
  const name = ctx.artistName
  const fields = tracks.value
    .filter((t) => value(t, 'track_artist') !== name)
    .map((t) => {
      const same = ofField(t.proposals, 'track_artist').find((p) => p.proposed_value === name)
      return {
        field: 'track_artist' as const,
        track: t.id,
        ...(same ? { proposal: same.id } : { value: name }),
      }
    })
  if (fields.length) ctx.save({ fields })
}
</script>

<template>
  <Card class="overflow-hidden">
    <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
      <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
        Треки · {{ tracks.length }}
      </h2>
      <Btn v-if="ctx.editable" size="sm" :disabled="ctx.busy" @click="artistToTracks">
        Исполнитель трека = исполнитель альбома
      </Btn>
    </div>
    <div v-for="(t, i) in tracks" :key="t.id" class="border-t border-line">
      <div class="flex items-center gap-2.5 px-4 py-2.5">
        <span class="flex w-[52px] shrink-0 justify-center">
          <Badge v-if="!t.playable" :title="`Браузер не играет ${t.format.toUpperCase()}`">
            {{ t.format }}
          </Badge>
          <PlayBtn
            v-else
            :size="30"
            :disabled="!t.audio_url"
            :playing="player.isPlaying(`candidate-track:${t.id}`)"
            @click="player.toggleTrack(ctx.playerTracks, i)"
          />
        </span>
        <span
          :class="[
            'w-9 shrink-0 font-mono text-[12.5px]',
            ctx.invalid.numbers.has(t.id) ? 'font-bold text-err-ink' : 'text-mut-ink',
          ]"
        >
          {{ number(t) }}
        </span>
        <button
          type="button"
          class="flex min-w-0 flex-1 items-center gap-2 text-left"
          :aria-expanded="open === t.id"
          @click="open = open === t.id ? null : t.id"
        >
          <span class="min-w-0 flex-1">
            <span
              :class="[
                'block truncate text-[13.5px] font-semibold',
                ctx.invalid.titles.has(t.id) && 'text-err-ink',
              ]"
            >
              {{ value(t, 'track_title') || 'без названия' }}
            </span>
            <span class="block truncate text-[12px] text-mut-ink">
              <span class="font-semibold text-brand-ink">{{ value(t, 'track_artist') }}</span>
              · {{ t.quality }}
            </span>
          </span>
          <span class="font-mono text-[12.5px] text-sub">{{ t.duration }}</span>
          <ChevronDown :size="15" :class="['shrink-0 text-faint', open === t.id && 'rotate-180']" />
        </button>
      </div>
      <div v-if="open === t.id" class="grid gap-3 bg-soft px-4 py-3 sm:grid-cols-2">
        <FieldChips
          label="Название"
          field="track_title"
          :track="t.id"
          :proposals="ofField(t.proposals, 'track_title')"
          :invalid="ctx.invalid.titles.has(t.id)"
        />
        <FieldChips
          label="Исполнитель"
          field="track_artist"
          :track="t.id"
          :proposals="ofField(t.proposals, 'track_artist')"
        />
      </div>
    </div>
  </Card>
</template>
