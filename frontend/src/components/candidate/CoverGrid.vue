<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, ZoomIn } from 'lucide-vue-next'

import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import Cover from '@/components/ui/Cover.vue'
import { plural } from '@/utils/format'
import { coverName, coverSize, SHORT } from './cover'
import CoverViewer from './CoverViewer.vue'
import { useCandidateCtx } from './useCandidate'

const SHOWN = 6
const ctx = useCandidateCtx()
const all = ref(false)
const viewing = ref<number | null>(null)

// Отмеченная обложка идёт первой
const covers = computed(() =>
  [...ctx.card.covers].sort((a, b) => Number(!!b.is_selected) - Number(!!a.is_selected)),
)
const visible = computed(() => (all.value ? covers.value : covers.value.slice(0, SHOWN)))
const select = (id: number | null) => ctx.save({ cover: id })
</script>

<template>
  <Card class="flex flex-col gap-3 p-5">
    <div class="flex items-baseline justify-between gap-2">
      <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">Обложка</h2>
      <span class="text-[12px] text-mut-ink">
        {{ covers.length }} {{ plural(covers.length, ['вариант', 'варианта', 'вариантов']) }}
      </span>
    </div>
    <p v-if="!covers.length" class="text-[13px] text-mut-ink">
      Обложек не нашлось — альбом ляжет без неё.
    </p>
    <div class="grid grid-cols-3 gap-x-2.5 gap-y-3">
      <div v-for="(c, i) in visible" :key="c.id" class="relative min-w-0">
        <button
          type="button"
          class="block w-full text-left disabled:cursor-default"
          :aria-pressed="!!c.is_selected"
          :disabled="!ctx.editable"
          @click="select(c.id)"
        >
          <span :class="['block rounded-md', c.is_selected && 'ring-2 ring-brand ring-offset-2']">
            <Cover :src="c.preview_url" :alt="coverName(c)" />
          </span>
          <span class="mt-1.5 block truncate font-mono text-[10.5px]" :title="coverName(c)">
            {{ coverName(c) }}
          </span>
          <span class="block truncate text-[11px] text-mut-ink">
            {{ [SHORT[c.source], coverSize(c)].filter(Boolean).join(' · ') }}
          </span>
        </button>
        <span
          v-if="c.is_selected"
          class="absolute -top-1.5 -right-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-brand text-white"
        >
          <Check :size="12" />
        </span>
        <!-- Компьютер: щелчок выбирает, лупа открывает просмотр -->
        <button
          type="button"
          aria-label="Показать обложку крупно"
          class="absolute top-1.5 left-1.5 hidden h-7 w-7 items-center justify-center rounded bg-ink/70 text-white hover:bg-ink md:flex"
          @click="viewing = i"
        >
          <ZoomIn :size="15" />
        </button>
        <!-- Телефон: нажатие сразу открывает просмотр -->
        <button
          type="button"
          aria-label="Показать обложку крупно"
          class="absolute inset-0 md:hidden"
          @click="viewing = i"
        />
      </div>
    </div>
    <div class="flex flex-wrap items-center justify-between gap-2.5">
      <label class="flex items-center gap-2 text-[13px] font-semibold text-sub">
        <input
          type="radio"
          name="cover"
          class="accent-brand"
          :checked="!covers.some((c) => c.is_selected)"
          :disabled="!ctx.editable"
          @change="select(null)"
        />
        Без обложки
      </label>
      <Btn v-if="!all && covers.length > SHOWN" size="sm" @click="all = true">
        Показать все {{ covers.length }}
      </Btn>
    </div>
    <CoverViewer v-model="viewing" :covers="covers" :editable="ctx.editable" @pick="select" />
  </Card>
</template>
