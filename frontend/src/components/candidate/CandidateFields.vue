<script setup lang="ts">
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import ArtistPicker from './ArtistPicker.vue'
import CandidateTracks from './CandidateTracks.vue'
import FieldChips from './FieldChips.vue'
import { ofField, useCandidateCtx, type FieldName } from './useCandidate'

const ctx = useCandidateCtx()

const fields: { field: FieldName; label: string; wide?: boolean }[] = [
  { field: 'album', label: 'Альбом', wide: true },
  { field: 'year', label: 'Год' },
  { field: 'genre', label: 'Жанр' },
  { field: 'edition', label: 'Издание', wide: true },
  { field: 'release_year', label: 'Год издания' },
  { field: 'country', label: 'Страна' },
  { field: 'label', label: 'Лейбл' },
  { field: 'catalog_number', label: 'Каталожный №' },
]
</script>

<template>
  <div class="flex flex-col gap-4">
    <Card class="flex flex-col gap-5 p-5">
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
          Поля альбома
        </h2>
        <div
          v-if="ctx.editable"
          class="flex flex-wrap items-center gap-1.5 text-[12px] font-semibold text-sub"
        >
          Взять всё из:
          <Btn
            v-for="s in ctx.sources"
            :key="s.source"
            size="sm"
            :disabled="ctx.busy"
            @click="ctx.takeAll(s.source)"
          >
            {{ s.label }}
          </Btn>
        </div>
      </div>
      <ArtistPicker />
      <div class="grid gap-x-4 gap-y-5 sm:grid-cols-2">
        <FieldChips
          v-for="f in fields"
          :key="f.field"
          :class="f.wide && 'sm:col-span-2'"
          :label="f.label"
          :field="f.field"
          :proposals="ofField(ctx.card.proposals, f.field)"
          :invalid="f.field === 'album' && ctx.invalid.album"
        />
      </div>
    </Card>
    <CandidateTracks />
  </div>
</template>
