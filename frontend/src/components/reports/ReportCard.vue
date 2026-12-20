<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import StatusBadge from '@/components/ui/StatusBadge.vue'
import { useFieldErrors } from '@/composables/useFieldErrors'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { formatDate, timeAgo } from '@/utils/format'

type Report = components['schemas']['Report']

const props = defineProps<{ report: Report }>()
const emit = defineEmits<{ updated: [report: Report] }>()

const auth = useAuthStore()
const toasts = useToastsStore()
const { errors, clear, fail } = useFieldErrors()
const resolution = ref('')
const busy = ref<'take' | 'fixed' | 'rejected' | null>(null)

const canHandle = computed(() => auth.can('reports.handle_report'))
const mine = computed(() => props.report.taken_by?.id === auth.user?.id)
// У сообщения о треке альбома в ответе нет: ссылка ведёт на его альбом
const subject = computed(() => {
  const { album, track } = props.report
  if (album) return { id: album.id, title: `${album.artist} — ${album.title}` }
  if (track) return { id: track.album_id, title: `Трек «${track.title}»` }
  return null
})
const meta = computed(() => {
  const { author, taken_by, taken_at, resolved_by, resolved_at, created_at } = props.report
  const parts = [`${author?.username ?? 'неизвестный'} · ${timeAgo(created_at)}`]
  if (taken_by) parts.push(`взял ${taken_by.username} ${timeAgo(taken_at)}`)
  if (resolved_by) parts.push(`закрыл ${resolved_by.username} ${formatDate(resolved_at)}`)
  return parts.join(' · ')
})

async function act(kind: 'take' | 'fixed' | 'rejected') {
  busy.value = kind
  clear()
  try {
    const id = props.report.id
    const updated =
      kind === 'take'
        ? await api.post<Report>(`reports/${id}/take`)
        : await api.post<Report>(`reports/${id}/resolve`, {
            status: kind,
            resolution: resolution.value,
          })
    toasts.ok(kind === 'take' ? 'Сообщение в работе' : 'Сообщение закрыто')
    emit('updated', updated)
  } catch (error) {
    fail(error)
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <article
    :class="[
      'flex flex-col gap-3 rounded-lg border bg-card px-5 py-[18px] shadow-[0_1px_2px_rgba(23,21,15,0.05)]',
      report.status === 'in_progress' ? 'border-brand/45' : 'border-line',
    ]"
  >
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="flex min-w-0 flex-[1_1_320px] flex-col gap-1.5">
        <div class="flex flex-wrap items-center gap-2">
          <StatusBadge kind="report" :status="report.status ?? 'created'" />
          <RouterLink
            v-if="subject"
            :to="`/albums/${subject.id}`"
            class="text-sm font-bold text-deep hover:text-brand"
          >
            {{ subject.title }}
          </RouterLink>
        </div>
        <p class="text-sm leading-relaxed whitespace-pre-line">{{ report.description }}</p>
        <span class="text-[12.5px] text-mut-ink">{{ meta }}</span>
      </div>
      <Btn
        v-if="canHandle && report.status === 'created'"
        variant="primary"
        size="sm"
        :loading="busy === 'take'"
        @click="act('take')"
      >
        Взять в работу
      </Btn>
    </div>

    <form
      v-if="canHandle && report.status === 'in_progress' && mine"
      class="flex flex-col gap-3"
      @submit.prevent
    >
      <Field label="Итог" :error="errors.resolution">
        <textarea
          v-model="resolution"
          rows="2"
          class="input"
          placeholder="Что исправили или почему отклонили"
        />
      </Field>
      <div class="flex flex-wrap gap-2.5">
        <Btn variant="primary" :loading="busy === 'fixed'" @click="act('fixed')">Исправлено</Btn>
        <Btn variant="danger" :loading="busy === 'rejected'" @click="act('rejected')">
          Отклонить
        </Btn>
      </div>
    </form>
    <p v-else-if="report.status === 'in_progress'" class="text-[12.5px] text-mut-ink">
      Сообщение разбирает {{ report.taken_by?.username }}.
    </p>
    <p
      v-else-if="report.resolution"
      class="rounded-md bg-soft px-3 py-2 text-[13px] leading-relaxed text-sub"
    >
      <b>Итог:</b> {{ report.resolution }}
    </p>
  </article>
</template>
