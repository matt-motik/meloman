<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import { plural } from '@/utils/format'
import FieldChips from './FieldChips.vue'
import { chosenValue, ofField, useCandidateCtx } from './useCandidate'

// Исполнитель альбома: чипы названия, похожие эталоны словаря или новый исполнитель
const ctx = useCandidateCtx()
const c = computed(() => ctx.card)
const proposals = computed(() => ofField(c.value.proposals, 'artist'))

const options = computed(() => {
  const list = c.value.similar_artists.map((a) => ({
    ...a,
    note: `${a.album_count} ${plural(a.album_count, ['альбом', 'альбома', 'альбомов'])} · сходство ${Math.round(a.similarity * 100)} %`,
  }))
  const chosen = c.value.chosen_artist
  if (chosen && !list.some((a) => a.id === chosen.id)) {
    list.unshift({ ...chosen, album_count: 0, similarity: 1, note: 'выбран' })
  }
  return list
})

const newName = ref(c.value.new_artist_name || chosenValue(proposals.value))
const newNote = ref(c.value.new_artist_disambiguation ?? '')
const bad = ref(false)
watch(
  () => [c.value.new_artist_name, c.value.new_artist_disambiguation],
  ([name, note]) => {
    if (name) {
      newName.value = name
      newNote.value = note ?? ''
    }
  },
)

async function chooseNew() {
  const name = newName.value.trim()
  if (name)
    bad.value = !(await ctx.save({ artist: { name, disambiguation: newNote.value.trim() } }))
}
</script>

<template>
  <div :class="['flex flex-col gap-3 rounded-md', ctx.invalid.artist && 'p-3 ring-1 ring-err']">
    <FieldChips label="Исполнитель" field="artist" :proposals="proposals" />
    <div class="flex flex-col rounded-md border border-line bg-soft px-3 py-1.5">
      <span class="py-1.5 text-[12px] font-bold text-sub">
        {{
          options.length
            ? 'Похожие в словаре — выберите, кто это'
            : 'В словаре похожих нет — исполнитель будет новым'
        }}
      </span>
      <label
        v-for="a in options"
        :key="a.id"
        class="flex min-h-9 items-center gap-2.5 border-t border-line text-[13.5px]"
      >
        <input
          type="radio"
          name="artist"
          class="accent-brand"
          :checked="c.chosen_artist?.id === a.id"
          :disabled="!ctx.editable"
          @change="ctx.save({ artist: { id: a.id } })"
        />
        <b>{{ a.name }}</b>
        <span v-if="a.disambiguation" class="text-mut-ink">({{ a.disambiguation }})</span>
        <span class="text-[12.5px] text-mut-ink">{{ a.note }}</span>
      </label>
      <label class="flex flex-wrap items-center gap-2.5 border-t border-line py-1.5 text-[13.5px]">
        <input
          type="radio"
          name="artist"
          class="accent-brand"
          :checked="!!c.new_artist_name"
          :disabled="!ctx.editable"
          @change="chooseNew"
        />
        <b>Новый исполнитель</b>
        <template v-if="ctx.editable">
          <input
            v-model="newName"
            class="input !h-8 min-w-32 flex-1"
            aria-label="Имя нового исполнителя"
            :aria-invalid="bad || undefined"
            @input="bad = false"
            @change="chooseNew"
          />
          <input
            v-model="newNote"
            class="input !h-8 min-w-32 flex-1"
            placeholder="Уточнение"
            aria-label="Уточнение"
            :aria-invalid="bad || undefined"
            @input="bad = false"
            @change="chooseNew"
          />
        </template>
        <span v-else-if="c.new_artist_name" class="text-mut-ink">{{ c.new_artist_name }}</span>
      </label>
    </div>
  </div>
</template>
