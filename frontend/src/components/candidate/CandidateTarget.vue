<script setup lang="ts">
import { computed } from 'vue'

import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import PathMono from '@/components/ui/PathMono.vue'
import CandidateActions from './CandidateActions.vue'
import CoverGrid from './CoverGrid.vue'
import DuplicatePanel from './DuplicatePanel.vue'
import { useCandidateCtx } from './useCandidate'

const ctx = useCandidateCtx()
const c = computed(() => ctx.card)
const open = computed(() => c.value.status === 'ready' || c.value.status === 'in_progress')

// Папки лесенкой: так видно, что внутри чего
const tree = computed(() =>
  c.value.target_path
    ? ['Collection', ...c.value.target_path.split('/')]
        .map((name, i) => `${'  '.repeat(i)}${name}/`)
        .join('\n')
    : '',
)
</script>

<template>
  <div class="flex flex-col gap-4">
    <Alert v-if="c.status === 'adding'" tone="info">
      Альбом добавляется в коллекцию: нарезка образа, теги, перенос файлов. Карточка обновится сама.
    </Alert>
    <Card v-else-if="c.status === 'accepted'" class="flex flex-col items-start gap-3 p-5">
      <p class="text-[13.5px] font-semibold text-ok-ink">Альбом добавлен в коллекцию.</p>
      <Btn v-if="c.album" :to="`/albums/${c.album}`" variant="primary"> Открыть в медиатеке </Btn>
    </Card>
    <Card v-else-if="c.status === 'rejected'" class="flex flex-col gap-2 p-5">
      <p class="text-[13.5px] font-semibold">Кандидат отклонён.</p>
      <p v-if="c.resolution_comment" class="text-[13px] text-sub">{{ c.resolution_comment }}</p>
      <p v-if="c.trash_path" class="text-[13px] text-sub">
        Папка ушла в корзину: <PathMono>{{ c.trash_path }}</PathMono>
      </p>
    </Card>

    <template v-if="open">
      <CoverGrid />
      <Card :class="['flex flex-col gap-3 p-5', ctx.attempted && !c.target_path && 'border-err']">
        <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">
          Куда ляжет
        </h2>
        <pre
          v-if="tree"
          class="overflow-x-auto rounded-lg bg-ink p-3 font-mono text-[12px] leading-relaxed text-[#ece8de]"
          >{{ tree }}</pre>
        <p v-else class="text-[13px] text-mut-ink">
          Путь пока не построить: выберите исполнителя, название альбома и названия треков.
        </p>
      </Card>
      <DuplicatePanel />
    </template>
    <CandidateActions />
  </div>
</template>
