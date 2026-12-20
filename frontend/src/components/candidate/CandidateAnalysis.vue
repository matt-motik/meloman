<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import PathMono from '@/components/ui/PathMono.vue'
import { useToastsStore } from '@/stores/toasts'
import { formatDateTime } from '@/utils/format'
import ReleaseRow from './ReleaseRow.vue'
import { useCandidateCtx } from './useCandidate'

type Release = components['schemas']['ReleaseVariant']
type Entry = components['schemas']['JournalEntry']

const ctx = useCandidateCtx()
const toasts = useToastsStore()
const c = computed(() => ctx.card)
const disabled = computed(() => !ctx.editable || ctx.busy)

const query = reactive({
  artist: c.value.detected_artist ?? '',
  album: c.value.detected_album ?? '',
  catalog_number: '',
})
const found = ref<Release[]>([])
const searching = ref(false)

async function search() {
  searching.value = true
  try {
    found.value = await api.get<Release[]>(`candidates/${c.value.id}/musicbrainz-search`, query)
    if (!found.value.length) toasts.info('В MusicBrainz ничего не нашлось')
  } catch (error) {
    toasts.apiError(error)
  } finally {
    searching.value = false
  }
}

async function choose(release: Release) {
  if (await ctx.chooseRelease(release.id)) found.value = []
}

const history = ref<Entry[]>([])
watch(
  () => c.value.updated_at,
  () =>
    api
      .get<{ results: Entry[] }>(`candidates/${c.value.id}/history`)
      .then((page) => (history.value = page.results))
      .catch(() => {}),
  { immediate: true },
)

const title = 'font-display text-[15px] font-semibold tracking-[0.08em] uppercase'
</script>

<template>
  <div class="flex flex-col gap-4">
    <Card class="flex flex-col gap-3 p-5">
      <h2 :class="title">Замечания разбора</h2>
      <p v-if="!c.parse_errors.length" class="text-[13px] text-mut-ink">Замечаний нет.</p>
      <div v-for="(issue, i) in c.parse_errors" :key="i" class="flex items-start gap-2.5">
        <span
          :class="[
            'flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[12px] font-extrabold',
            issue.level === 'error' ? 'bg-err/10 text-err-ink' : 'bg-brand/10 text-brand-ink',
          ]"
        >
          {{ issue.level === 'error' ? '×' : '!' }}
        </span>
        <div class="min-w-0">
          <p class="text-[13px] leading-snug font-semibold">{{ issue.message }}</p>
          <PathMono v-if="issue.path">{{ issue.path }}</PathMono>
        </div>
      </div>
    </Card>

    <Card class="flex flex-col gap-3 p-5">
      <h2 :class="title">Издание в MusicBrainz</h2>
      <p v-if="!c.musicbrainz_releases.length" class="text-[13px] text-mut-ink">
        Подходящих изданий не нашлось.
      </p>
      <ReleaseRow
        v-for="r in c.musicbrainz_releases"
        :key="r.id"
        :release="r"
        :tracks="c.track_count"
        :selected="c.musicbrainz_release_id === r.id"
        :disabled="disabled"
        @choose="choose(r)"
      />
      <form
        v-if="ctx.editable"
        class="flex flex-col gap-2 border-t border-dashed border-line pt-3"
        @submit.prevent="search"
      >
        <span class="text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase">
          Не то издание? Найти самому
        </span>
        <input
          v-model="query.artist"
          class="input"
          placeholder="Исполнитель"
          aria-label="Исполнитель"
        />
        <div class="flex gap-2">
          <input v-model="query.album" class="input" placeholder="Альбом" aria-label="Альбом" />
          <input
            v-model="query.catalog_number"
            class="input"
            placeholder="Каталожный №"
            aria-label="Каталожный номер"
          />
        </div>
        <Btn type="submit" :loading="searching">Искать в MusicBrainz</Btn>
        <ReleaseRow
          v-for="r in found"
          :key="r.id"
          :release="r"
          :tracks="c.track_count"
          :disabled="disabled"
          @choose="choose(r)"
        />
      </form>
    </Card>

    <Card class="flex flex-col gap-2.5 p-5">
      <h2 :class="title">История</h2>
      <div class="flex max-h-72 flex-col gap-2 overflow-y-auto">
        <div v-for="e in history" :key="e.id" class="flex gap-2.5 text-[12.5px] leading-snug">
          <span class="w-[118px] shrink-0 font-mono text-[11.5px] text-mut-ink">{{
            formatDateTime(e.created_at)
          }}</span>
          <span
            ><b>{{ e.user?.username ?? 'Система' }}</b> {{ e.message }}</span
          >
        </div>
      </div>
    </Card>
  </div>
</template>
